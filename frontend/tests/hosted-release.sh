#!/bin/bash
# Synthetic native identity test. VERIFY_ONLY removes all Keychain and UI code.
set -eu
cd "$(dirname "$0")/.."
work=$(mktemp -d /private/tmp/hosted-release.XXXXXX)
trap 'rm -r "$work"' EXIT
app="$work/Synthetic.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
main="$app/Contents/MacOS/Parent"
cat > "$app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>Parent</string>
<key>CFBundleIdentifier</key><string>ai.jarvis.sprint19.product-candidate3</string>
<key>CFBundlePackageType</key><string>APPL</string>
</dict></plist>
PLIST
clang -x c -o "$main" - <<'C'
#include <unistd.h>
#include <sys/wait.h>
int main(int argc, char **argv) {
    int status;
    pid_t pid = fork();
    if (!pid) { execl(argv[1], argv[1], NULL); _exit(2); }
    if (pid < 0 || waitpid(pid, &status, 0) != pid || !WIFEXITED(status)) return 2;
    return WEXITSTATUS(status);
}
C
flags=(-DVERIFY_ONLY)
if [[ $# == 1 ]]; then
    runtime=$(cd "$1" && pwd -P)
    backend="$app/Contents/Resources/backend"
    mkdir "$backend" "$work/state"
    chmod 700 "$work/state"
    cp -Rc "$runtime" "$backend/python"
    cp -R ../backend/app ../backend/desktop_backend.py "$backend/"
    mv "$backend/app/llm/desktop_keychain.py" "$backend/app/llm/real_adapter.py"
    cp tests/fixtures/renewal_embedding.py "$backend/app/llm/desktop_keychain.py"
    cat > "$work/mock.c" <<'C'
#include <string.h>
static char data[3][1024] = {"synthetic"};
static int lengths[3] = {9};
static int allowed;
void mock_allow_chat(void) { allowed = 1; }
int broker_begin_chat(void) {
    int previous = allowed;
    allowed = 0;
    return previous;
}
int broker_read(int slot, void *bytes, int capacity) {
    if (slot < 0 || slot > 2 || !lengths[slot] || lengths[slot] > capacity) return -1;
    memcpy(bytes, data[slot], lengths[slot]);
    return lengths[slot];
}
int broker_insert(int slot, const void *bytes, int length) {
    if (slot < 1 || slot > 2 || lengths[slot] || length < 1 || length > 1024) return -1;
    memcpy(data[slot], bytes, length);
    lengths[slot] = length;
    return 0;
}
C
    digest=$(printf synthetic | shasum -a 256 | awk '{print $1}')
    flags+=(-DCHECK_EMBEDDING=\"$work/state\" -DREVIEWED_FREE_BOLT_KEY_SHA256=\"$digest\" "$work/mock.c")
fi
printf 'sealed' > "$app/Contents/Resources/check"
codesign -s - --force "$app"
pin=$(codesign -dv --verbose=4 "$app" 2>&1 | awk -F= '/^CDHash=/{print $2}')
[[ $pin =~ ^[a-f0-9]{40}$ ]]
compile() {
    clang -fobjc-arc -Wall -Werror -framework AppKit -framework Security "$@" electron/macos/JarvisHostedBroker.m -o "$work/check"
}
deny() {
    local code=0
    "$@" || code=$?
    test "$code" = 1
}
compile
deny "$main" "$work/check"
compile -DREVIEWED_CDHASH=\"$pin\"
deny "$main" "$work/check"  # Even an exact parent cannot enable an unreviewed account.
compile "${flags[@]}" -DREVIEWED_CDHASH=\"$pin\"
deny "$work/check"
if [[ $# == 1 ]]; then
    codesign --verify --deep --strict "$app"
    mkfifo "$work/control"
    exec 3<> "$work/control"
    env -i NVIDIA_API_KEY=synthetic-excluded PYTHONPATH=excluded /usr/bin/sandbox-exec -p "(version 1)(allow default)(deny network*)(allow network* (local unix-socket (literal \"\")) (remote unix-socket (literal \"\")))(deny file-write*)(allow file-write* (subpath \"$work/state\") (literal \"/dev/null\"))" "$main" "$work/check" <&3
    test -f "$work/state/verified"
    echo 'PASS: isolated interpreter, protected-store ABI, credential exclusion, one renewal, separate chat authorization and mission handoff.'
else
    "$main" "$work/check"
fi
printf 'changed' > "$app/Contents/Resources/check"
deny "$main" "$work/check"
codesign -s - --force "$app"
deny "$main" "$work/check"
echo 'PASS: exact parent only; denied absent pin, unrelated caller, changed resource and re-sign.'
