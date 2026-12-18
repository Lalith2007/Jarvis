// Standalone broker. Compile after sealing the candidate. No CLI, key export,
// environment-driven interpreter, or Python loaded before signature validation.
#import <AppKit/AppKit.h>
#import <Security/Security.h>
#import <dlfcn.h>
#import <sys/resource.h>
#import <sys/stat.h>
#import <pwd.h>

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

#ifndef VERIFY_ONLY
static BOOL provisioning;
// Only this process contains the Keychain adapter. Insert-only: never overwrite
// an existing credential, reservation or receipt. No synchronizable items.
static NSMutableDictionary *item(int slot) {
    if (owner != getppid() || slot < 0 || slot > 2) return nil;
    return [@{(__bridge id)kSecClass: (__bridge id)kSecClassGenericPassword,
              (__bridge id)kSecAttrService: [@"ai.jarvis.bolt.v1." stringByAppendingString:releasePin],
              (__bridge id)kSecAttrAccount: @[@"credential", @"reserved", @"passed"][slot],
              (__bridge id)kSecAttrSynchronizable: @NO} mutableCopy];
}

__attribute__((visibility("default"))) int broker_insert(int slot, const void *bytes, int length) {
    NSMutableDictionary *query = item(slot);
    if (!query || (slot == 0) != provisioning || !bytes || length < 1 || length > 1024) return -1;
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
    [data getBytes:bytes length:data.length];
    return (int)data.length;
}

#endif

#if !defined(VERIFY_ONLY) || defined(CHECK_EMBEDDING)
static int runRenewal(NSURL *backend, NSString *root) {
    // Never search the working directory, shell Python, user site, .pth files or PYTHONPATH.
    // Resolve code only inside the checked resource seal. An external owner pipe is mandatory.
    struct stat input;
    if (fstat(STDIN_FILENO, &input) || !(S_ISFIFO(input.st_mode) || S_ISSOCK(input.st_mode))) return 1;
    struct stat directory;
    char resolved[PATH_MAX];
    if (!root || !realpath(root.fileSystemRepresentation, resolved) || strcmp(root.fileSystemRepresentation, resolved) ||
        lstat(root.fileSystemRepresentation, &directory) || !S_ISDIR(directory.st_mode) ||
        directory.st_uid != getuid() || (directory.st_mode & 077)) return 1;
    NSString *state = [root stringByAppendingPathComponent:@"broker-state-v1"];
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
        "import sys,time,pathlib; deadline=time.monotonic()+30; from app.llm.desktop_keychain import run_native_renewal; "
        "run_native_renewal(sys.argv[1],pathlib.Path(sys.argv[2]),deadline)",
        REVIEWED_CDHASH, (char *)root.fileSystemRepresentation, NULL};
    return start(8, args);
}

#endif

#ifndef VERIFY_ONLY
static int provision(void) {
    NSAlert *dialog = [NSAlert new];
    dialog.messageText = @"Save your existing NVIDIA key in Keychain?";
    dialog.informativeText = @"Only for this J.A.R.V.I.S. broker. This does not authorize any requests.";
    NSSecureTextField *field = [[NSSecureTextField alloc] initWithFrame:NSMakeRect(0, 0, 340, 28)];
    field.placeholderString = @"Existing NVIDIA API key";
    dialog.accessoryView = field;
    [dialog addButtonWithTitle:@"Cancel"];
    [dialog addButtonWithTitle:@"Save in Keychain"];
    dialog.window.initialFirstResponder = field;
    if ([dialog runModal] != NSAlertSecondButtonReturn || !verifiedBackend()) return 1;
    NSString *value = field.stringValue;
    field.stringValue = @"";
    if ([value rangeOfString:@"\\Anvapi-[A-Za-z0-9_-]{20,1000}\\z" options:NSRegularExpressionSearch].location == NSNotFound) return 1;
    provisioning = YES;
    return broker_insert(0, value.UTF8String, (int)value.length) != 0;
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
        return runRenewal(backend, @CHECK_EMBEDDING);
#else
        return 0;
#endif
#else
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        [NSApp activateIgnoringOtherApps:YES];
        NSAlert *action = [NSAlert new];
        action.messageText = @"NVIDIA conversation setup";
        action.informativeText = @"Renewal sends one synthetic arithmetic check to NVIDIA Nemotron 3.5 Bolt, free only, within 30 seconds. No chat, tools, files or previous turns. No retry.";
        [action addButtonWithTitle:@"Cancel"];
        [action addButtonWithTitle:@"Save existing key…"];
        [action addButtonWithTitle:@"Authorize one check"];
        NSModalResponse response = [action runModal];
        if (response == NSAlertSecondButtonReturn) return provision();
        if (response != NSAlertThirdButtonReturn) return 1;
        alarm(30);
        NSURL *checked = verifiedBackend();
        if (!checked || ![checked isEqual:backend]) return 1;
        struct passwd *user = getpwuid(getuid());
        if (!user) return 1;
        NSString *root = [[NSString stringWithUTF8String:user->pw_dir] stringByAppendingPathComponent:@".local/state/jarvis/nvidia-qualification-v1"];
        return runRenewal(checked, root);
#endif
    }
}
