// AppKit integration test: replace the field editor's paste action in this
// disposable process. Never inspect or change the user's clipboard.
#define main broker_main
#include "../electron/macos/JarvisHostedBroker.m"
#undef main
#import <objc/runtime.h>

static int pastes;
static void insertSample(NSTextView *editor, SEL action, id sender) {
    pastes++;
    [editor insertText:@"sample" replacementRange:editor.selectedRange];
}

static NSEvent *shortcut(NSWindow *window, NSEventModifierFlags flags) {
    return [NSEvent keyEventWithType:NSEventTypeKeyDown location:NSZeroPoint modifierFlags:flags
        timestamp:0 windowNumber:window.windowNumber context:nil characters:@"v"
        charactersIgnoringModifiers:@"v" isARepeat:NO keyCode:9];
}

int main(void) {
    @autoreleasepool {
        [NSApplication sharedApplication];
        NSAlert *dialog = [NSAlert new];
        NSSecureTextField *field = [[BrokerSecureField alloc] initWithFrame:NSMakeRect(0, 0, 340, 28)];
        assert([field isKindOfClass:NSSecureTextField.class]);
        dialog.accessoryView = field;
        [dialog addButtonWithTitle:@"Cancel"];
        NSWindow *window = dialog.window;
        window.initialFirstResponder = field;
        dispatch_async(dispatch_get_main_queue(), ^{
            [field selectText:nil];
            NSTextView *editor = (NSTextView *)window.firstResponder;
            assert([editor isKindOfClass:NSTextView.class] && editor.delegate == (id)field);
            Method paste = class_getInstanceMethod(editor.class, @selector(paste:));
            assert(paste);
            class_replaceMethod(editor.class, @selector(paste:), (IMP)insertSample, method_getTypeEncoding(paste));
            [editor insertText:@"typed-" replacementRange:editor.selectedRange];
            NSEventModifierFlags cmd = NSEventModifierFlagCommand;
            [window performKeyEquivalent:shortcut(window, 0)];
            [window performKeyEquivalent:shortcut(window, cmd | NSEventModifierFlagControl)];
            assert(!pastes);
            assert([window performKeyEquivalent:shortcut(window, cmd)]);
            assert(pastes == 1 && [field.stringValue isEqualToString:@"typed-sample"]);
            [window makeFirstResponder:nil];
            [window performKeyEquivalent:shortcut(window, cmd)];
            assert(pastes == 1);
            [NSApp stopModal];
        });
        [dialog runModal];
        puts("PASS: masked field, typing, focused Cmd+V, modifier and focus isolation");
    }
}
