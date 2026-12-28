#!/bin/bash
# Explicit macOS integration test. Writes only a random, synthetic service in the
# user's Keychain. Never run as part of CI, ordinary startup or package builds.
# The test harness supplies an owner PID; it does not test the signed parent UI.
set -euo pipefail
[[ $(uname -s) == Darwin && ${1:-} == --synthetic-only && $# == 1 ]] || exit 2
cd "$(dirname "$0")/.."
umask 077
work=$(mktemp -d /private/tmp/jarvis-keychain.XXXXXX)
created=false
cleanup() {
  if $created && ! "$work/first/broker" remove; then
    rm -f "$work/sample"
    echo "Synthetic item cleanup failed; retained removal binary in $work" >&2
    exit 1
  fi
  rm -r "$work"
}
trap cleanup EXIT
mkdir "$work/first" "$work/next"
# Random namespace and ephemeral test data; only a digest enters the binary.
openssl rand 32 > "$work/sample"
nonce=$(openssl rand -hex 20)
cat > "$work/check.m" <<'OBJC'
#define main broker_entry
#include "JarvisHostedBroker.m"
#undef main
int main(int argc, const char **argv) {
    @autoreleasepool {
        if (argc != 2) return 2;
        owner = getppid();
        if (!noninteractiveKeychain()) return 3;
        NSString *operation = [NSString stringWithUTF8String:argv[1]];
        NSMutableDictionary *query = item(0);
        if (!query || ![query[(__bridge id)kSecAttrService] hasPrefix:@"ai.jarvis.bolt.v1.synthetic-"]) return 4;
        if ([operation isEqual:@"remove"]) {
            if (SecItemDelete((__bridge CFDictionaryRef)query)) return 5;
            return SecItemCopyMatching((__bridge CFDictionaryRef)query, NULL) == errSecItemNotFound ? 0 : 6;
        }
        unsigned char sample[32] = {0};
        if (![operation isEqual:@"deny"] && fread(sample, 1, sizeof(sample), stdin) != sizeof(sample)) return 13;
        if ([operation isEqual:@"insert"]) {
            provisioning = YES;
            if (!broker_insert(0, "different", 9)) return 7;
            return broker_insert(0, sample, sizeof(sample)) ? 8 : 0;
        }
        if ([operation isEqual:@"deny"]) {
            query[(__bridge id)kSecReturnData] = @YES;
            CFTypeRef data = NULL;
            OSStatus result = SecItemCopyMatching((__bridge CFDictionaryRef)query, &data);
            if (data) CFRelease(data);
            if (result != errSecInteractionNotAllowed && result != errSecAuthFailed) {
                fprintf(stderr,"Unexpected access status: %d\n", (int)result);
                return 9;
            }
            return 0;
        }
        if (![operation isEqual:@"read"]) return 10;
        provisioning = YES;
        if (!broker_insert(0, sample, sizeof(sample))) return 11;
        provisioning = NO;
        char buffer[1024] = {0};
        owner = -1;
        if (broker_read(0, buffer, sizeof(buffer)) != -1) return 14;
        owner = getppid();
        int length = broker_read(0, buffer, sizeof(buffer));
        BOOL matched = length == sizeof(sample) && !memcmp(buffer, sample, sizeof(sample));
        memset_s(buffer, sizeof(buffer), 0, sizeof(buffer));
        return matched ? 0 : 12;
    }
}
OBJC
digest=$(shasum -a 256 < "$work/sample" | awk '{print $1}')
clang -Wall -Werror -fobjc-arc -framework Security -framework AppKit -Ielectron/macos \
  -DREVIEWED_CDHASH=\"synthetic-$nonce\" -DREVIEWED_FREE_BOLT_KEY_SHA256=\"$digest\" "$work/check.m" -o "$work/first/broker"
codesign -s - --force --identifier ai.jarvis.synthetic.broker "$work/first/broker"
cp "$work/first/broker" "$work/next/broker"
cp "$work/first/broker" "$work/unrelated"
codesign -s - --force --identifier ai.jarvis.synthetic.unrelated "$work/unrelated"
codesign -s - --force --identifier ai.jarvis.synthetic.broker --options runtime "$work/next/broker"
"$work/first/broker" insert < "$work/sample"
created=true
"$work/first/broker" read < "$work/sample"
"$work/unrelated" deny
# A lookalike at another path with the same identifier but a different CDHash.
"$work/next/broker" deny
cp "$work/first/broker" "$work/next/original"
"$work/next/original" read < "$work/sample"
"$work/first/broker" remove
created=false
echo 'PASS: synthetic insert, duplicate denial, unrelated executable denied, moved relaunch, removal and absence.'
