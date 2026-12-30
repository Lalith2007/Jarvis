// Standalone broker. Compile after sealing the candidate. No CLI, key export,
// environment-driven interpreter, or Python loaded before signature validation.
#import <AppKit/AppKit.h>
#import <Security/Security.h>
#import <CommonCrypto/CommonDigest.h>
#import <dlfcn.h>
#import <sys/resource.h>
#import <sys/stat.h>
#import <pwd.h>
#import <sandbox.h>

#ifndef REVIEWED_CDHASH
#define REVIEWED_CDHASH ""
#endif
static NSString *const releasePin = @REVIEWED_CDHASH;
static pid_t owner;

static NSURL *verifiedBackend(void) {
    if (owner <= 1 || owner != getppid() || releasePin.length != 40 ||
        [releasePin rangeOfCharacterFromSet:[[NSCharacterSet characterSetWithCharactersInString:@"0123456789abcdef"] invertedSet]].location != NSNotFound) return nil;
    NSString *rule = [NSString stringWithFormat:@"identifier \"ai.jarvis.sprint19.product-candidate3\" and cdhash H\"%@\"", releasePin];
    NSDictionary *attrs = @{(__bridge id)kSecGuestAttributePid: @(owner)};
    SecCodeRef parent = NULL;
    SecStaticCodeRef disk = NULL;
    SecRequirementRef requirement = NULL;
    CFURLRef location = NULL;
    NSURL *backend = nil;
    if (!SecRequirementCreateWithString((__bridge CFStringRef)rule, 0, &requirement) &&
        !SecCodeCopyGuestWithAttributes(NULL, (__bridge CFDictionaryRef)attrs, 0, &parent) &&
        !SecCodeCheckValidity(parent, kSecCSStrictValidate, requirement) &&
        !SecCodeCopyStaticCode(parent, 0, &disk) &&
        !SecStaticCodeCheckValidity(disk, kSecCSStrictValidate | kSecCSCheckNestedCode | kSecCSCheckAllArchitectures, requirement) &&
        !SecCodeCopyPath(disk, 0, &location) && getppid() == owner) {
        NSURL *app = [(__bridge NSURL *)location URLByResolvingSymlinksInPath];
        backend = [app URLByAppendingPathComponent:@"Contents/Resources/backend"];
    }
    if (location) CFRelease(location);
    if (requirement) CFRelease(requirement);
    if (disk) CFRelease(disk);
    if (parent) CFRelease(parent);
    return backend;
}

#if !defined(VERIFY_ONLY) || defined(CHECK_EMBEDDING)
// Supplied by the private release build only for the reviewed free-only account.
// Neither owner consent nor a successful probe establishes the account policy.
#ifndef REVIEWED_FREE_BOLT_KEY_SHA256
#define REVIEWED_FREE_BOLT_KEY_SHA256 ""
#endif
static BOOL matchesReviewedKey(const void *bytes, int length) {
#ifdef LOCAL_KEYCHAIN_CHECK
    const char *pin = LOCAL_KEYCHAIN_CHECK;
#else
    const char *pin = REVIEWED_FREE_BOLT_KEY_SHA256;
#endif
    if (strlen(pin) != CC_SHA256_DIGEST_LENGTH * 2) return NO;
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(bytes, (CC_LONG)length, digest);
    const char *hex = "0123456789abcdef";
    unsigned char difference = 0;
    for (int i = 0; i < CC_SHA256_DIGEST_LENGTH; i++) {
        difference |= pin[2*i] ^ hex[digest[i] >> 4];
        difference |= pin[2*i + 1] ^ hex[digest[i] & 15];
    }
    return !difference;
}

#endif

#ifndef VERIFY_ONLY
// Do not turn a denied read, ACL change or locked Keychain into an implicit
// access prompt. The application's separate default-cancel dialogs remain.
static BOOL noninteractiveKeychain(void) {
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    return SecKeychainSetUserInteractionAllowed(false) == errSecSuccess;
#pragma clang diagnostic pop
}

static BOOL provisioning;
static BOOL conversation;
static int notify = -1;

static NSMutableDictionary *item(int slot);

// The unidirectional signal lets Electron hand the other socket endpoint to Runtime.
// A renewal-only process cannot turn its receipt into a conversation grant.
__attribute__((visibility("default"))) int broker_begin_chat(void) {
    if (!conversation || owner != getppid() || notify < 0) return 0;
    // The single approved conversation cannot restart its budget on relaunch.
    NSMutableDictionary *spent = item(1);
    if (!spent) return 0;
    spent[(__bridge id)kSecAttrAccount] = @"conversation-started";
    spent[(__bridge id)kSecValueData] = [releasePin dataUsingEncoding:NSASCIIStringEncoding];
    if (SecItemAdd((__bridge CFDictionaryRef)spent, NULL) != errSecSuccess) return 0;
    int fd = notify;
    notify = -1;
    int sent = write(fd, "B", 1) == 1;
    close(fd);
    return sent;
}
// Only this process contains the Keychain adapter. Insert-only: never overwrite
// an existing credential, reservation or receipt. No synchronizable items.
static NSMutableDictionary *item(int slot) {
    if (owner != getppid() || slot < 0 || slot > 2) return nil;
#ifdef LOCAL_KEYCHAIN_CHECK
    if (slot != 0 || strlen(REVIEWED_FREE_BOLT_KEY_SHA256)) return nil;
    NSString *service = @"ai.jarvis.local-keychain-check.v1.";
#else
    if (strlen(REVIEWED_FREE_BOLT_KEY_SHA256) != 64) return nil;
    NSString *service = @"ai.jarvis.bolt.v1.";
#endif
    return [@{(__bridge id)kSecClass: (__bridge id)kSecClassGenericPassword,
              (__bridge id)kSecAttrService: [service stringByAppendingString:releasePin],
              (__bridge id)kSecAttrAccount: @[@"credential", @"reserved", @"passed"][slot],
              (__bridge id)kSecAttrSynchronizable: @NO} mutableCopy];
}

__attribute__((visibility("default"))) int broker_insert(int slot, const void *bytes, int length) {
    NSMutableDictionary *query = item(slot);
    if (!query || conversation || (slot == 0) != provisioning || !bytes || length < 1 || length > 1024) return -1;
    if (slot == 0 && !matchesReviewedKey(bytes, length)) return -1;
    query[(__bridge id)kSecValueData] = [NSData dataWithBytes:bytes length:length];
    return SecItemAdd((__bridge CFDictionaryRef)query, NULL) == errSecSuccess ? 0 : -1;
}

__attribute__((visibility("default"))) int broker_read(int slot, void *bytes, int capacity) {
    NSMutableDictionary *query = item(slot);
    if (!query || provisioning || !bytes || capacity != 1024) return -1;
    query[(__bridge id)kSecReturnData] = @YES;
    query[(__bridge id)kSecMatchLimit] = (__bridge id)kSecMatchLimitOne;
    CFTypeRef found = NULL;
    if (SecItemCopyMatching((__bridge CFDictionaryRef)query, &found) != errSecSuccess) return -1;
    NSData *data = CFBridgingRelease(found);
    if (![data isKindOfClass:NSData.class] || !data.length || data.length > (NSUInteger)capacity) return -1;
    if (slot == 0 && !matchesReviewedKey(data.bytes, (int)data.length)) return -1;
    [data getBytes:bytes length:data.length];
    return (int)data.length;
}

#endif

#if !defined(VERIFY_ONLY) || defined(CHECK_EMBEDDING)
static int runBroker(NSURL *backend, NSString *root, BOOL chat, NSString *scratch) {
    // Never search the working directory, shell Python, user site, .pth files or PYTHONPATH.
    // Resolve code only inside the checked resource seal. An external owner pipe is mandatory.
    struct stat input;
    if (fstat(STDIN_FILENO, &input) || !(S_ISFIFO(input.st_mode) || S_ISSOCK(input.st_mode))) return 1;
    struct stat directory;
    char resolved[PATH_MAX];
    if (!root || !realpath(root.fileSystemRepresentation, resolved) || strcmp(root.fileSystemRepresentation, resolved) ||
        lstat(root.fileSystemRepresentation, &directory) || !S_ISDIR(directory.st_mode) ||
        directory.st_uid != getuid() || (directory.st_mode & 077)) return 1;
    NSString *state = scratch ?: [root stringByAppendingPathComponent:@"broker-state-v1"];
    if (!realpath(backend.fileSystemRepresentation, resolved)) return 1;
    NSString *base = [NSString stringWithUTF8String:resolved];
    if (!base || [base containsString:@":"] || ![base hasSuffix:@".app/Contents/Resources/backend"]) return 1;
    for (NSString *name in @[@"desktop_hosted_fixture.py", @"desktop_voice_fixture.py"]) {
        if ([NSFileManager.defaultManager fileExistsAtPath:[base stringByAppendingPathComponent:name]]) return 1;
    }
    NSString *lib = [base stringByAppendingPathComponent:@"python/lib"];
    NSString *stdlib = [lib stringByAppendingPathComponent:@"python3.11"];
    NSString *paths = [@[stdlib, [stdlib stringByAppendingPathComponent:@"lib-dynload"],
                          [stdlib stringByAppendingPathComponent:@"site-packages"], base] componentsJoinedByString:@":"];
    if (mkdir(state.fileSystemRepresentation, 0700) && errno != EEXIST) return 1;
    if (lstat(state.fileSystemRepresentation, &directory) || !S_ISDIR(directory.st_mode) ||
        directory.st_uid != getuid() || (directory.st_mode & 077)) return 1;
    for (NSString *name in NSProcessInfo.processInfo.environment.allKeys) {
        if (unsetenv(name.UTF8String)) return 1;
    }
#ifndef VERIFY_ONLY
    if (chat && (!S_ISSOCK(input.st_mode) || (notify = dup(STDOUT_FILENO)) < 0)) return 1;
#endif
    if (setenv("TMPDIR", state.fileSystemRepresentation, 1) || setenv("PATH", "/usr/bin:/bin", 1) || setenv("HOME", state.fileSystemRepresentation, 1) ||
        setenv("JARVIS_DESKTOP_LOCAL_ONLY", "1", 1) || setenv("JARVIS_DESKTOP_STATE_DIR", state.fileSystemRepresentation, 1) ||
        chdir(base.fileSystemRepresentation) || !freopen("/dev/null", "w", stdout)) return 1;
#ifndef VERIFY_ONLY
    if (!freopen("/dev/null", "w", stderr)) return 1;
#endif
    void *py = dlopen([lib stringByAppendingPathComponent:@"libpython3.11.dylib"].fileSystemRepresentation, RTLD_NOW | RTLD_GLOBAL);
#ifdef CHECK_EMBEDDING
    fprintf(stderr, "Interpreter: %s\n", py ? "loaded" : dlerror());
#endif
    if (!py) return 1;
    wchar_t *(*decode)(const char *, size_t *) = dlsym(py, "Py_DecodeLocale");
    void (*setPath)(const wchar_t *) = dlsym(py, "Py_SetPath");
    int (*start)(int, char **) = dlsym(py, "Py_BytesMain");
    if (!decode || !setPath || !start) return 1;
    wchar_t *search = decode(paths.fileSystemRepresentation, NULL);
    if (!search) return 1;
    setPath(search);
    char *args[] = {"JarvisHostedBroker", "-I", "-S", "-B", "-c",
        scratch ? "import sys,pathlib; from app.llm.desktop_keychain import check_native_runtime; "
                  "check_native_runtime(pathlib.Path(sys.argv[2]))" :
        chat ? "import sys,pathlib,socket; from app.llm.desktop_keychain import serve_native_chat; "
               "serve_native_chat(sys.argv[1],pathlib.Path(sys.argv[2]),socket.socket(fileno=0))" :
        "import sys,time,pathlib; deadline=time.monotonic()+30; from app.llm.desktop_keychain import run_native_renewal; "
        "run_native_renewal(sys.argv[1],pathlib.Path(sys.argv[2]),deadline)",
        REVIEWED_CDHASH, (char *)root.fileSystemRepresentation, NULL};
    return start(8, args);
}

#endif

#ifndef VERIFY_ONLY
// The standalone broker has no Edit menu. Forward only an explicit Cmd+V
// to AppKit's own focused secure editor; never fetch the pasteboard here.
@interface BrokerSecureField : NSSecureTextField
@end
@implementation BrokerSecureField
- (BOOL)performKeyEquivalent:(NSEvent *)event {
    NSEventModifierFlags modifiers = event.modifierFlags & NSEventModifierFlagDeviceIndependentFlagsMask;
    if ((modifiers & ~NSEventModifierFlagCapsLock) == NSEventModifierFlagCommand &&
        [event.charactersIgnoringModifiers.lowercaseString isEqualToString:@"v"] &&
        self.enabled && self.editable) {
        NSText *editor = self.currentEditor;
        if (editor && editor == self.window.firstResponder) {
            [editor paste:self];
            return YES;
        }
    }
    return [super performKeyEquivalent:event];
}
@end

static int saveField(NSSecureTextField *field) {
    NSString *value = field.stringValue;
    field.stringValue = @"";
    if ([value rangeOfString:@"\\Anvapi-[A-Za-z0-9_-]{20,1000}\\z" options:NSRegularExpressionSearch].location == NSNotFound) return 1;
    provisioning = YES;
    int result = broker_insert(0, value.UTF8String, (int)value.length);
    provisioning = NO;
    return result != 0;
}

// An accessory process can lose its initial activation before runModal
// orders the panel. Request focus once the modal event loop is running.
static NSModalResponse presentSetup(NSAlert *dialog) {
    NSWindow *panel = dialog.window;
    __block BOOL focused = NO;
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    id observer = [center addObserverForName:NSWindowDidBecomeKeyNotification object:panel
        queue:nil usingBlock:^(NSNotification *note) { focused = YES; }];
    dispatch_async(dispatch_get_main_queue(), ^{
        if (NSApp.modalWindow != panel || getppid() != owner) return;
        [NSApp activateIgnoringOtherApps:YES];
        [panel makeKeyAndOrderFront:nil];
    });
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 3 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        if (!focused && !panel.isKeyWindow && NSApp.modalWindow == panel) [NSApp stopModalWithCode:NSModalResponseAbort];
    });
    NSModalResponse result = [dialog runModal];
    [center removeObserver:observer];
    if (result == NSModalResponseAbort) exit(26);
    return result;
}

static void returnToChat(void) {
    if (NSApp.active && getppid() == owner) {
        NSRunningApplication *parent = [NSRunningApplication runningApplicationWithProcessIdentifier:owner];
        if (!parent) return;
        if (@available(macOS 14.0, *)) [NSApp yieldActivationToApplication:parent];
        [parent activateWithOptions:0];
    }
}

static int provision(void);
#ifdef LOCAL_KEYCHAIN_CHECK
// A public, release-derived marker, never an account secret. This build has
// no live pin, no access to production slots and no route to provider dispatch.
static int checkStorage(void) {
    if (strlen(REVIEWED_FREE_BOLT_KEY_SHA256) || !noninteractiveKeychain()) return 1;
    NSMutableDictionary *query = item(0);
    if (!query) return 1;
    OSStatus status = SecItemCopyMatching((__bridge CFDictionaryRef)query, NULL);
    [NSApplication sharedApplication];
    [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
    [NSApp activateIgnoringOtherApps:YES];
    if (status == errSecItemNotFound) return provision() ? 1 : 21;
    if (status != errSecSuccess) return 1;
    NSAlert *review = [NSAlert new];
    review.messageText = @"Verify and remove the synthetic Keychain marker?";
    review.informativeText = @"This checks local access only. No NVIDIA request or conversation will be authorized.";
    [review addButtonWithTitle:@"Cancel"];
    [review addButtonWithTitle:@"Verify and remove"];
    if (presentSetup(review) != NSAlertSecondButtonReturn || !verifiedBackend()) return 1;
    char buffer[1024] = {0};
    int length = broker_read(0, buffer, sizeof(buffer));
    memset_s(buffer, sizeof(buffer), 0, sizeof(buffer));
    if (length != 46 || owner != getppid() || SecItemDelete((__bridge CFDictionaryRef)query)) return 1;
    return SecItemCopyMatching((__bridge CFDictionaryRef)query, NULL) == errSecItemNotFound ? 22 : 1;
}
#endif
static int provision(void) {
    NSAlert *dialog = [NSAlert new];
#ifdef LOCAL_KEYCHAIN_CHECK
    dialog.messageText = @"Save a synthetic Keychain marker?";
    dialog.informativeText = @"Type CHECK ONLY below. Never enter a real key. Reopen the app and run the check again to verify and remove the marker.";
#else
    dialog.messageText = @"Save your existing NVIDIA key in Keychain?";
    dialog.informativeText = @"Only for this J.A.R.V.I.S. broker. This does not authorize any requests.";
#endif
    NSSecureTextField *field = [[BrokerSecureField alloc] initWithFrame:NSMakeRect(0, 0, 340, 28)];
#ifdef LOCAL_KEYCHAIN_CHECK
    field.placeholderString = @"CHECK ONLY";
#else
    field.placeholderString = @"Type or paste your existing NVIDIA key (⌘V)";
#endif
    dialog.accessoryView = field;
    [dialog addButtonWithTitle:@"Cancel"];
    [dialog addButtonWithTitle:@"Save in Keychain"];
    dialog.window.initialFirstResponder = field;
    if (presentSetup(dialog) != NSAlertSecondButtonReturn || !verifiedBackend()) return 1;
#ifdef LOCAL_KEYCHAIN_CHECK
    if (![field.stringValue isEqualToString:@"CHECK ONLY"]) return 1;
    field.stringValue = [@"nvapi-" stringByAppendingString:releasePin];
#endif
    return saveField(field);
}
#endif

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        owner = getppid();
        struct rlimit limit = {0, 0};
        if (argc != 1 || setrlimit(RLIMIT_CORE, &limit)) return 1;
        NSURL *backend = verifiedBackend();
        if (!backend) return 1;
#ifdef VERIFY_ONLY
#ifdef CHECK_EMBEDDING
        if (!matchesReviewedKey("synthetic", 9) || matchesReviewedKey("different", 9)) return 1;
        return runBroker(backend, @CHECK_EMBEDDING, NO, nil);
#else
        return 0;
#endif
#else
        struct passwd *user = getpwuid(getuid());
        if (!user) return 1;
        NSString *root = [[NSString stringWithUTF8String:user->pw_dir] stringByAppendingPathComponent:@".local/state/jarvis/nvidia-qualification-v1"];
        // No live pin: only a denied dispatch, never a renewal or receipt.
        if (!strlen(REVIEWED_FREE_BOLT_KEY_SHA256)) {
            int success = 20;
#ifdef LOCAL_KEYCHAIN_CHECK
            success = checkStorage();
            returnToChat();
            if (success == 1) return 1;
#endif
            char temporary[] = "/private/tmp/jarvis-readiness.XXXXXX";
            if (!mkdtemp(temporary)) return 1;
            NSString *scratch = [NSString stringWithUTF8String:temporary];
            NSString *policy = [NSString stringWithFormat:@"(version 1)(allow default)(deny network*)(allow network* (local unix-socket (literal \"\")) (remote unix-socket (literal \"\")))(deny file-write*)(allow file-write* (subpath \"%@\") (literal \"/dev/null\"))", scratch];
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
            if (sandbox_init(policy.UTF8String, 0, NULL)) { rmdir(temporary); return 1; }
#pragma clang diagnostic pop
            alarm(30);
            int result = runBroker(backend, root, NO, scratch);
            BOOL removed = [NSFileManager.defaultManager removeItemAtPath:scratch error:nil];
            return !result && removed && getppid() == owner ? success : 1;
        }
#ifdef LOCAL_KEYCHAIN_CHECK
        return 1;
#else
        if (strlen(REVIEWED_FREE_BOLT_KEY_SHA256) != 64 || !noninteractiveKeychain()) return 1;
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        [NSApp activateIgnoringOtherApps:YES];
        NSAlert *action = [NSAlert new];
        action.messageText = @"NVIDIA conversation setup";
        action.informativeText = @"Renewal sends one synthetic arithmetic check to NVIDIA Nemotron 3.5 Bolt, free only, within 30 seconds. No chat, tools, files or previous turns. No retry.";
        [action addButtonWithTitle:@"Cancel"];
        [action addButtonWithTitle:@"Save existing key…"];
        [action addButtonWithTitle:@"Authorize one check"];
        [action addButtonWithTitle:@"Review conversation…"];
        NSModalResponse response = presentSetup(action);
        if (response == NSAlertSecondButtonReturn) {
            int result = provision() ? 1 : 23;
            returnToChat();
            return result;
        }
        if (response == NSAlertFirstButtonReturn + 3) {
            NSAlert *grant = [NSAlert new];
            grant.messageText = @"Allow one NVIDIA conversation?";
            grant.informativeText = @"Free-only Nemotron 3.5 Bolt. Up to 10 requests in 15 minutes. Only text you type and up to 3 completed pairs from this conversation. No audio, files, tools or saved memory. Each request is limited to 4,096 estimated input units and 128 output tokens. End access at any time in Settings.";
            [grant addButtonWithTitle:@"Cancel"];
            [grant addButtonWithTitle:@"Allow typed conversation"];
            if (presentSetup(grant) != NSAlertSecondButtonReturn) { returnToChat(); return 1; }
            conversation = YES;
        } else if (response != NSAlertThirdButtonReturn) { returnToChat(); return 1; }
        returnToChat();
        alarm(conversation ? 900 : 30);
        NSURL *checked = verifiedBackend();
        if (!checked || ![checked isEqual:backend]) return 1;
        // Do not burn the insert-only renewal reservation on missing provisioning.
        char buffer[1024] = {0};
        int length = broker_read(0, buffer, sizeof(buffer));
        memset_s(buffer, sizeof(buffer), 0, sizeof(buffer));
        if (length <= 0) return 25;
        int result = runBroker(checked, root, conversation, nil);
        return !conversation && !result ? 24 : result;
#endif
#endif
    }
}
