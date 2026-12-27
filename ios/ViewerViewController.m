#import "ViewerViewController.h"
#import <GameController/GameController.h>
#import "LanDeskSession.h"
#import "RemoteView.h"
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>

static UIColor *ldColor(uint32_t hex) {
    return [UIColor colorWithRed:((hex >> 16) & 0xFF) / 255.0
                           green:((hex >> 8) & 0xFF) / 255.0
                            blue:(hex & 0xFF) / 255.0
                           alpha:1.0];
}

static NSString *ldFormatSize(int64_t size) {
    double value = (double)MAX((int64_t)0, size);
    NSArray<NSString *> *units = @[@"字节", @"千字节", @"兆字节", @"吉字节"];
    NSInteger unit = 0;
    while (value >= 1024.0 && unit < (NSInteger)units.count - 1) {
        value /= 1024.0;
        unit++;
    }
    if (unit == 0) {
        return [NSString stringWithFormat:@"%lld 字节", (long long)value];
    }
    return [NSString stringWithFormat:@"%.1f %@", value, units[unit]];
}

@interface LDKeyboardField : UITextField
@property(nonatomic, copy, nullable) void (^onBackspace)(void);
@end

@implementation LDKeyboardField

- (void)deleteBackward {
    if (self.markedTextRange == nil) {
        if (self.onBackspace != nil) {
            self.onBackspace();
        }
        return;
    }
    [super deleteBackward];
}

@end

@interface LDKeyButton : UIButton
@property(nonatomic, copy) NSString *keyName;
@property(nonatomic, assign) BOOL modifierKey;
@end

@implementation LDKeyButton
@end

@interface LDKeyboardPanelController : UIViewController
@property(nonatomic, copy, nullable) void (^onPhoneKeyboard)(void);
@end

@implementation LDKeyboardPanelController {
    NSMutableArray<NSString *> *_activeModifiers;
    NSMutableDictionary<NSString *, UIButton *> *_modifierButtons;
    UILabel *_statusLabel;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = [UIColor clearColor];
    _activeModifiers = [NSMutableArray array];
    _modifierButtons = [NSMutableDictionary dictionary];

    UIControl *backdrop = [[UIControl alloc] init];
    backdrop.backgroundColor = [UIColor colorWithWhite:0.0 alpha:0.18];
    backdrop.translatesAutoresizingMaskIntoConstraints = NO;
    [backdrop addTarget:self action:@selector(closeTapped) forControlEvents:UIControlEventTouchUpInside];
    [self.view addSubview:backdrop];

    UIView *panel = [[UIView alloc] init];
    panel.backgroundColor = ldColor(0xF2F2F7);
    panel.layer.cornerRadius = 18.0;
    panel.layer.masksToBounds = YES;
    panel.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:panel];

    UIView *topBar = [[UIView alloc] init];
    topBar.backgroundColor = ldColor(0xFFFFFF);
    topBar.translatesAutoresizingMaskIntoConstraints = NO;
    [panel addSubview:topBar];

    UILabel *title = [[UILabel alloc] init];
    title.text = @"电脑键盘";
    title.textColor = ldColor(0x1C1C1E);
    title.font = [UIFont systemFontOfSize:17 weight:UIFontWeightBold];
    title.translatesAutoresizingMaskIntoConstraints = NO;
    [topBar addSubview:title];

    UIButton *phone = [UIButton buttonWithType:UIButtonTypeCustom];
    [phone setTitle:@"手机键盘" forState:UIControlStateNormal];
    [phone setTitleColor:ldColor(0xFFFFFF) forState:UIControlStateNormal];
    phone.titleLabel.font = [UIFont systemFontOfSize:13 weight:UIFontWeightSemibold];
    phone.backgroundColor = ldColor(0x0A84FF);
    phone.layer.cornerRadius = 8.0;
    phone.translatesAutoresizingMaskIntoConstraints = NO;
    [phone addTarget:self action:@selector(phoneTapped) forControlEvents:UIControlEventTouchUpInside];
    [topBar addSubview:phone];

    UIButton *close = [UIButton buttonWithType:UIButtonTypeCustom];
    [close setTitle:@"收起" forState:UIControlStateNormal];
    [close setTitleColor:ldColor(0x1C1C1E) forState:UIControlStateNormal];
    close.titleLabel.font = [UIFont systemFontOfSize:13 weight:UIFontWeightSemibold];
    close.backgroundColor = ldColor(0xF2F2F7);
    close.layer.cornerRadius = 8.0;
    close.translatesAutoresizingMaskIntoConstraints = NO;
    [close addTarget:self action:@selector(closeTapped) forControlEvents:UIControlEventTouchUpInside];
    [topBar addSubview:close];

    UIScrollView *scroll = [[UIScrollView alloc] init];
    scroll.translatesAutoresizingMaskIntoConstraints = NO;
    scroll.alwaysBounceVertical = YES;
    [panel addSubview:scroll];

    UIStackView *stack = [[UIStackView alloc] init];
    stack.axis = UILayoutConstraintAxisVertical;
    stack.spacing = 5.0;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    [scroll addSubview:stack];

    [NSLayoutConstraint activateConstraints:@[
        [backdrop.topAnchor constraintEqualToAnchor:self.view.topAnchor],
        [backdrop.leadingAnchor constraintEqualToAnchor:self.view.leadingAnchor],
        [backdrop.trailingAnchor constraintEqualToAnchor:self.view.trailingAnchor],
        [backdrop.bottomAnchor constraintEqualToAnchor:self.view.bottomAnchor],
        [panel.leadingAnchor constraintEqualToAnchor:self.view.leadingAnchor],
        [panel.trailingAnchor constraintEqualToAnchor:self.view.trailingAnchor],
        [panel.bottomAnchor constraintEqualToAnchor:self.view.bottomAnchor],
        [panel.heightAnchor constraintEqualToAnchor:self.view.heightAnchor multiplier:0.55],
        [topBar.topAnchor constraintEqualToAnchor:panel.topAnchor],
        [topBar.leadingAnchor constraintEqualToAnchor:panel.leadingAnchor],
        [topBar.trailingAnchor constraintEqualToAnchor:panel.trailingAnchor],
        [topBar.heightAnchor constraintEqualToConstant:50.0],
        [title.leadingAnchor constraintEqualToAnchor:topBar.leadingAnchor constant:14.0],
        [title.centerYAnchor constraintEqualToAnchor:topBar.centerYAnchor],
        [title.trailingAnchor constraintLessThanOrEqualToAnchor:phone.leadingAnchor constant:-8.0],
        [close.trailingAnchor constraintEqualToAnchor:topBar.trailingAnchor constant:-14.0],
        [close.centerYAnchor constraintEqualToAnchor:topBar.centerYAnchor],
        [close.widthAnchor constraintEqualToConstant:60.0],
        [close.heightAnchor constraintEqualToConstant:32.0],
        [phone.trailingAnchor constraintEqualToAnchor:close.leadingAnchor constant:-8.0],
        [phone.centerYAnchor constraintEqualToAnchor:topBar.centerYAnchor],
        [phone.widthAnchor constraintEqualToConstant:78.0],
        [phone.heightAnchor constraintEqualToConstant:32.0],
        [scroll.topAnchor constraintEqualToAnchor:topBar.bottomAnchor],
        [scroll.leadingAnchor constraintEqualToAnchor:panel.leadingAnchor],
        [scroll.trailingAnchor constraintEqualToAnchor:panel.trailingAnchor],
        [scroll.bottomAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.bottomAnchor],
        [stack.topAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.topAnchor constant:10.0],
        [stack.leadingAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.leadingAnchor constant:10.0],
        [stack.trailingAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.trailingAnchor constant:-10.0],
        [stack.bottomAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.bottomAnchor constant:-16.0],
        [stack.widthAnchor constraintEqualToAnchor:scroll.frameLayoutGuide.widthAnchor constant:-20.0],
    ]];

    _statusLabel = [[UILabel alloc] init];
    _statusLabel.text = @"点击按键发送到电脑；先点控制键 / 切换键 / 上档键 / 开始键再点按键可发送组合键。";
    _statusLabel.textColor = ldColor(0x0A84FF);
    _statusLabel.font = [UIFont systemFontOfSize:12 weight:UIFontWeightMedium];
    _statusLabel.numberOfLines = 0;
    [stack addArrangedSubview:_statusLabel];

    [self addRowToStack:stack titles:@[@"控制键", @"切换键", @"上档键", @"开始键"] keys:@[@"ctrl", @"alt", @"shift", @"win"] modifier:YES];
    [self addRowToStack:stack titles:@[@"Esc", @"F1", @"F2", @"F3", @"F4", @"F5", @"F6"] keys:@[@"esc", @"f1", @"f2", @"f3", @"f4", @"f5", @"f6"] modifier:NO];
    [self addRowToStack:stack titles:@[@"F7", @"F8", @"F9", @"F10", @"F11", @"F12", @"PrtSc"] keys:@[@"f7", @"f8", @"f9", @"f10", @"f11", @"f12", @"printscreen"] modifier:NO];
    [self addRowToStack:stack titles:@[@"1", @"2", @"3", @"4", @"5", @"6", @"7", @"8", @"9", @"0", @"-", @"="] keys:@[@"1", @"2", @"3", @"4", @"5", @"6", @"7", @"8", @"9", @"0", @"minus", @"equals"] modifier:NO];
    [self addRowToStack:stack titles:@[@"Tab", @"Q", @"W", @"E", @"R", @"T", @"Y", @"U", @"I", @"O", @"P", @"[", @"]"] keys:@[@"tab", @"q", @"w", @"e", @"r", @"t", @"y", @"u", @"i", @"o", @"p", @"bracketleft", @"bracketright"] modifier:NO];
    [self addRowToStack:stack titles:@[@"Caps", @"A", @"S", @"D", @"F", @"G", @"H", @"J", @"K", @"L", @";", @"'", @"Enter"] keys:@[@"caps", @"a", @"s", @"d", @"f", @"g", @"h", @"j", @"k", @"l", @"semicolon", @"quote", @"enter"] modifier:NO];
    [self addRowToStack:stack titles:@[@"Z", @"X", @"C", @"V", @"B", @"N", @"M", @",", @".", @"/", @"\\", @"⌫"] keys:@[@"z", @"x", @"c", @"v", @"b", @"n", @"m", @"comma", @"period", @"slash", @"backslash", @"backspace"] modifier:NO];
    [self addRowToStack:stack titles:@[@"Space", @"Del", @"Ins", @"Home", @"End", @"PgUp", @"PgDn", @"Pause"] keys:@[@"space", @"delete", @"insert", @"home", @"end", @"pageup", @"pagedown", @"pause"] modifier:NO];
    [self addRowToStack:stack titles:@[@"←", @"↑", @"↓", @"→"] keys:@[@"left", @"up", @"down", @"right"] modifier:NO];
}

- (BOOL)prefersStatusBarHidden {
    return YES;
}

- (void)closeTapped {
    [self dismissViewControllerAnimated:YES completion:nil];
}

- (void)phoneTapped {
    void (^callback)(void) = self.onPhoneKeyboard;
    [self dismissViewControllerAnimated:YES completion:^{
        if (callback != nil) {
            callback();
        }
    }];
}

- (void)addRowToStack:(UIStackView *)stack titles:(NSArray<NSString *> *)titles keys:(NSArray<NSString *> *)keys modifier:(BOOL)modifier {
    UIStackView *row = [[UIStackView alloc] init];
    row.axis = UILayoutConstraintAxisHorizontal;
    row.distribution = UIStackViewDistributionFillEqually;
    row.alignment = UIStackViewAlignmentFill;
    row.spacing = 4.0;
    for (NSUInteger i = 0; i < titles.count && i < keys.count; i++) {
        LDKeyButton *button = [LDKeyButton buttonWithType:UIButtonTypeCustom];
        button.keyName = keys[i];
        button.modifierKey = modifier;
        [button setTitle:titles[i] forState:UIControlStateNormal];
        [button setTitleColor:ldColor(0x1C1C1E) forState:UIControlStateNormal];
        button.titleLabel.font = [UIFont systemFontOfSize:(modifier ? 13.0 : 11.0) weight:UIFontWeightSemibold];
        button.titleLabel.adjustsFontSizeToFitWidth = YES;
        button.titleLabel.minimumScaleFactor = 0.55;
        button.backgroundColor = ldColor(0xF2F2F7);
        button.layer.cornerRadius = 6.0;
        button.layer.borderWidth = 1.0;
        button.layer.borderColor = ldColor(0xE5E5EA).CGColor;
        [button.heightAnchor constraintEqualToConstant:38.0].active = YES;
        [button addTarget:self action:@selector(keyTapped:) forControlEvents:UIControlEventTouchUpInside];
        if (modifier) {
            _modifierButtons[button.keyName] = button;
        }
        [row addArrangedSubview:button];
    }
    [stack addArrangedSubview:row];
}

- (NSString *)labelForModifier:(NSString *)modifier {
    if ([modifier isEqualToString:@"ctrl"]) {
        return @"控制键";
    }
    if ([modifier isEqualToString:@"alt"]) {
        return @"切换键";
    }
    if ([modifier isEqualToString:@"shift"]) {
        return @"上档键";
    }
    if ([modifier isEqualToString:@"win"]) {
        return @"开始键";
    }
    return modifier;
}

- (void)updateModifierButtons {
    for (NSString *key in _modifierButtons) {
        UIButton *button = _modifierButtons[key];
        BOOL active = [_activeModifiers containsObject:key];
        button.backgroundColor = active ? ldColor(0x0A84FF) : ldColor(0xF2F2F7);
        [button setTitleColor:active ? ldColor(0xFFFFFF) : ldColor(0x1C1C1E) forState:UIControlStateNormal];
        button.layer.borderColor = (active ? ldColor(0x409CFF) : ldColor(0xE5E5EA)).CGColor;
    }
}

- (void)keyTapped:(LDKeyButton *)button {
    if (button.modifierKey) {
        if ([_activeModifiers containsObject:button.keyName]) {
            [_activeModifiers removeObject:button.keyName];
        } else {
            [_activeModifiers addObject:button.keyName];
        }
        [self updateModifierButtons];
        if (_activeModifiers.count == 0) {
            _statusLabel.text = @"未选择修饰键";
        } else {
            NSMutableArray<NSString *> *parts = [NSMutableArray array];
            for (NSString *mod in @[@"ctrl", @"alt", @"shift", @"win"]) {
                if ([_activeModifiers containsObject:mod]) {
                    [parts addObject:[self labelForModifier:mod]];
                }
            }
            _statusLabel.text = [NSString stringWithFormat:@"修饰键：%@", [parts componentsJoinedByString:@" + "]];
        }
        return;
    }
    NSMutableArray<NSString *> *keys = [NSMutableArray array];
    NSMutableArray<NSString *> *display = [NSMutableArray array];
    for (NSString *mod in @[@"ctrl", @"alt", @"shift", @"win"]) {
        if ([_activeModifiers containsObject:mod]) {
            [keys addObject:mod];
            [display addObject:[self labelForModifier:mod]];
        }
    }
    NSString *keyLabel = [button titleForState:UIControlStateNormal] ?: button.keyName;
    if (keys.count == 0) {
        [[LanDeskSession sharedSession] sendKey:@"tap" key:button.keyName];
        _statusLabel.text = [NSString stringWithFormat:@"已发送：%@", keyLabel];
    } else {
        [keys addObject:button.keyName];
        [[LanDeskSession sharedSession] sendCombo:keys];
        _statusLabel.text = [NSString stringWithFormat:@"已发送：%@ + %@", [display componentsJoinedByString:@" + "], keyLabel];
    }
    [_activeModifiers removeAllObjects];
    [self updateModifierButtons];
}

@end

@interface ViewerViewController () <LDSessionDelegate, RemoteViewDelegate, UIDocumentPickerDelegate, UITextFieldDelegate>
@property(nonatomic, strong) RemoteView *remoteView;
@property(nonatomic, strong) AVSampleBufferDisplayLayer *videoLayer;
@property(nonatomic, strong) UIView *topBar;
@property(nonatomic, strong) UILabel *hostTitleLabel;
@property(nonatomic, strong) UILabel *modeBadgeLabel;
@property(nonatomic, strong) UILabel *statsLabel;
@property(nonatomic, strong) UIButton *keyboardButton;
@property(nonatomic, strong) UIButton *zoomButton;
@property(nonatomic, strong) UIButton *toolsButton;
@property(nonatomic, strong) UIButton *disconnectButton;
@property(nonatomic, strong) UIButton *collapseButton;
@property(nonatomic, strong) UIButton *expandButton;
@property(nonatomic, strong) NSLayoutConstraint *rowsTrailingConstraint;
@property(nonatomic, strong) NSArray<NSLayoutConstraint *> *row2ButtonWidthConstraints;
@property(nonatomic, strong) LDKeyboardField *keyboardField;
@property(nonatomic, assign) BOOL resettingKeyboardField;
@property(nonatomic, strong) UIView *keyboardBar;
@property(nonatomic, strong) UIButton *kbPhoneButton;
@property(nonatomic, strong) UIButton *kbPcButton;
@property(nonatomic, strong) UIButton *kbCloseButton;
@property(nonatomic, strong) UIScrollView *kbShortcutScroll;
@property(nonatomic, strong) UIStackView *kbShortcutRow;
@property(nonatomic, strong, nullable) NSLayoutConstraint *keyboardBarBottomConstraint;
@property(nonatomic, assign) BOOL phoneKeyboardActive;
@property(nonatomic, assign) NSInteger currentFps;
@property(nonatomic, strong) UIView *hintContainer;
@property(nonatomic, strong) UILabel *hintLabel;
@property(nonatomic, strong, nullable) NSTimer *hintTimer;
@property(nonatomic, copy) NSString *mode;
@property(nonatomic, assign) BOOL finishing;
@property(nonatomic, assign) BOOL clipboardInitialized;
@property(nonatomic, copy) NSString *lastClipboard;
@property(nonatomic, assign) BOOL gameMode;
@property(nonatomic, assign) BOOL gamepadAvailable;
@property(nonatomic, strong, nullable) GCController *gamepadController;
@property(nonatomic, strong, nullable) NSTimer *pingTimer;
@property(nonatomic, assign) CGFloat latencyMs;
@property(nonatomic, strong) UIView *netPanel;
@property(nonatomic, strong) UIView *bottomBar;
@property(nonatomic, strong) UILabel *netLabel;
@property(nonatomic, strong) UILabel *netWarnLabel;
@property(nonatomic, strong) UIButton *netLowerButton;
@property(nonatomic, strong) NSLayoutConstraint *netPanelTopConstraint;
@property(nonatomic, assign) CGFloat netFps;
@property(nonatomic, assign) CGFloat netKbps;
@property(nonatomic, assign) NSInteger netDropped;
@property(nonatomic, assign) NSInteger netTargetFps;
@property(nonatomic, copy) NSString *netQuality;
@property(nonatomic, assign) NSInteger netUnstableCount;
@property(nonatomic, assign) BOOL netInitialShown;
@property(nonatomic, strong, nullable) NSTimer *netHideTimer;
@end

@implementation ViewerViewController

- (void)dealloc {
    [[NSNotificationCenter defaultCenter] removeObserver:self];
    [_hintTimer invalidate];
    [_pingTimer invalidate];
    [_netHideTimer invalidate];
    if (self.gamepadController != nil) {
        self.gamepadController.extendedGamepad.valueChangedHandler = nil;
    }
    [LanDeskSession sharedSession].videoLayer = nil;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = [UIColor blackColor];
    self.mode = @"view";
    self.lastClipboard = @"";
    self.currentFps = [LanDeskSession defaultFps];
    self.netQuality = @"high";
    self.netTargetFps = self.currentFps;
    [self buildUI];
    [LanDeskSession sharedSession].delegate = self;
    [LanDeskSession sharedSession].videoLayer = self.videoLayer;
    self.remoteView.delegate = self;
    [[NSNotificationCenter defaultCenter] addObserver:self
                                             selector:@selector(pasteboardChanged:)
                                                 name:UIPasteboardChangedNotification
                                               object:nil];
    [[NSNotificationCenter defaultCenter] addObserver:self
                                             selector:@selector(keyboardWillChangeFrame:)
                                                 name:UIKeyboardWillChangeFrameNotification
                                               object:nil];
    [[NSNotificationCenter defaultCenter] addObserver:self
                                             selector:@selector(keyboardWillHide:)
                                                 name:UIKeyboardWillHideNotification
                                               object:nil];
    [[NSNotificationCenter defaultCenter] addObserver:self
                                             selector:@selector(gamepadDidConnect:)
                                                 name:GCControllerDidConnectNotification
                                               object:nil];
    [[NSNotificationCenter defaultCenter] addObserver:self
                                             selector:@selector(gamepadDidDisconnect:)
                                                 name:GCControllerDidDisconnectNotification
                                               object:nil];
    [GCController startWirelessControllerDiscoveryWithCompletionHandler:nil];
    for (GCController *controller in [GCController controllers]) {
        [self configureGamepad:controller];
    }
    LDHelloInfo *info = [LanDeskSession sharedSession].info;
    if (info != nil) {
        [self applyInfo:info];
    }
}

- (void)viewDidAppear:(BOOL)animated {
    [super viewDidAppear:animated];
    if ([LanDeskSession sharedSession].state != LDSessionStateConnected) {
        if (!self.finishing) {
            self.finishing = YES;
            [self popViewer];
        }
        return;
    }
    [LanDeskSession sharedSession].delegate = self;
    LDHelloInfo *info = [LanDeskSession sharedSession].info;
    if (info != nil) {
        [self applyInfo:info];
    }
    if (!self.clipboardInitialized) {
        self.clipboardInitialized = YES;
        NSString *remote = [LanDeskSession sharedSession].lastClipboard;
        if (remote.length > 0) {
            [self applyRemoteClipboard:remote];
        }
    }
    if ([self.mode isEqualToString:@"control"]) {
        [self showHint:@"单指拖动移动指针 · 单指点击=左键 · 双指点击=右键 · 单指长按=左键长按 · 双指长按=右键长按 · 三指滑动=滚轮 · 双指捏合=缩放" duration:5.0];
    }
    [self applyRotationMode];
    if (self.pingTimer == nil) {
        self.pingTimer = [NSTimer scheduledTimerWithTimeInterval:1.0 target:self selector:@selector(sendPing) userInfo:nil repeats:YES];
    }
}

- (void)sendPing {
    [[LanDeskSession sharedSession] sendPing];
}

- (void)gamepadDidConnect:(NSNotification *)notification {
    if ([notification.object isKindOfClass:GCController.class]) {
        [self configureGamepad:notification.object];
    }
}

- (void)gamepadDidDisconnect:(NSNotification *)notification {
    if (notification.object == self.gamepadController) {
        self.gamepadController = nil;
        [self showHint:@"手柄已断开"];
    }
}

- (void)configureGamepad:(GCController *)controller {
    if (controller == nil) {
        return;
    }
    self.gamepadController = controller;
    if (controller.extendedGamepad == nil) {
        return;
    }
    __weak typeof(self) weakSelf = self;
    controller.extendedGamepad.valueChangedHandler = ^(GCExtendedGamepad *gamepad, GCControllerElement *element) {
        [weakSelf sendGamepadState];
    };
    [self showHint:@"已连接手柄"];
    [self sendGamepadState];
}

- (void)sendGamepadState {
    if (!self.gameMode || self.gamepadController == nil) {
        return;
    }
    GCExtendedGamepad *pad = self.gamepadController.extendedGamepad;
    if (pad == nil) {
        return;
    }
    NSMutableDictionary<NSString *, NSNumber *> *buttons = [NSMutableDictionary dictionary];
    buttons[@"a"] = @(pad.buttonA.isPressed);
    buttons[@"b"] = @(pad.buttonB.isPressed);
    buttons[@"x"] = @(pad.buttonX.isPressed);
    buttons[@"y"] = @(pad.buttonY.isPressed);
    buttons[@"lb"] = @(pad.leftShoulder.isPressed);
    buttons[@"rb"] = @(pad.rightShoulder.isPressed);
    buttons[@"back"] = @(pad.buttonOptions.isPressed);
    buttons[@"start"] = @(pad.buttonMenu.isPressed);
    buttons[@"up"] = @(pad.dpad.up.isPressed);
    buttons[@"down"] = @(pad.dpad.down.isPressed);
    buttons[@"left"] = @(pad.dpad.left.isPressed);
    buttons[@"right"] = @(pad.dpad.right.isPressed);
    if ([pad respondsToSelector:@selector(leftThumbstickButton)]) {
        buttons[@"ls"] = @(pad.leftThumbstickButton.isPressed);
    }
    if ([pad respondsToSelector:@selector(rightThumbstickButton)]) {
        buttons[@"rs"] = @(pad.rightThumbstickButton.isPressed);
    }
    if ([pad respondsToSelector:@selector(buttonHome)]) {
        buttons[@"guide"] = @(pad.buttonHome.isPressed);
    }
    NSDictionary<NSString *, NSNumber *> *axes = @{
        @"lx": @(pad.leftThumbstick.xAxis.value),
        @"ly": @(pad.leftThumbstick.yAxis.value),
        @"rx": @(pad.rightThumbstick.xAxis.value),
        @"ry": @(pad.rightThumbstick.yAxis.value),
        @"lt": @(pad.leftTrigger.value),
        @"rt": @(pad.rightTrigger.value),
    };
    [[LanDeskSession sharedSession] sendGamepadButtons:buttons axes:axes];
}

- (void)toggleGameMode {
    if (![self.mode isEqualToString:@"control"]) {
        [self showHint:@"当前为仅观看模式，无法开启游戏模式"];
        return;
    }
    self.gameMode = !self.gameMode;
    [[LanDeskSession sharedSession] setGameMode:self.gameMode];
    if (self.gameMode) {
        [self showHint:@"正在开启游戏模式：低延迟 + 全画质 + 手柄输入"];
        [self sendGamepadState];
    } else {
        [self showHint:@"游戏模式已关闭"];
    }
}

- (BOOL)prefersStatusBarHidden {
    return YES;
}

- (BOOL)prefersHomeIndicatorAutoHidden {
    return YES;
}

- (UIStatusBarStyle)preferredStatusBarStyle {
    return UIStatusBarStyleLightContent;
}

- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    self.videoLayer.frame = self.view.bounds;
    if (self.netPanelTopConstraint != nil) {
        CGFloat top = self.topBar.hidden ? self.view.safeAreaInsets.top + 52.0 : self.topBar.frame.size.height + 8.0;
        self.netPanelTopConstraint.constant = top;
    }
    BOOL compact = self.view.bounds.size.width < 500.0;
    CGFloat buttonWidth = compact ? 48.0 : 58.0;
    for (NSLayoutConstraint *constraint in self.row2ButtonWidthConstraints) {
        constraint.constant = buttonWidth;
    }
    self.rowsTrailingConstraint.constant = compact ? -8.0 : -12.0;
}

- (void)viewWillTransitionToSize:(CGSize)size withTransitionCoordinator:(id<UIViewControllerTransitionCoordinator>)coordinator {
    [super viewWillTransitionToSize:size withTransitionCoordinator:coordinator];
    [coordinator animateAlongsideTransition:^(id<UIViewControllerTransitionCoordinatorContext> context) {
        [self.view setNeedsLayout];
    } completion:^(id<UIViewControllerTransitionCoordinatorContext> context) {
        self.videoLayer.frame = self.view.bounds;
        [self.view layoutIfNeeded];
    }];
}

- (BOOL)shouldAutorotate {
    return YES;
}

- (NSInteger)rotationMode {
    NSInteger mode = [[NSUserDefaults standardUserDefaults] integerForKey:@"viewer_rotation_mode"];
    if (mode < 0 || mode > 2) {
        return 0;
    }
    return mode;
}

- (NSString *)rotationModeLabel {
    NSInteger mode = [self rotationMode];
    if (mode == 1) {
        return @"锁定横屏";
    }
    if (mode == 2) {
        return @"锁定竖屏";
    }
    return @"跟随系统";
}

- (UIInterfaceOrientationMask)supportedInterfaceOrientations {
    NSInteger mode = [self rotationMode];
    if (mode == 1) {
        return UIInterfaceOrientationMaskLandscape;
    }
    if (mode == 2) {
        return UIInterfaceOrientationMaskPortrait;
    }
    if ([[UIDevice currentDevice] userInterfaceIdiom] == UIUserInterfaceIdiomPad) {
        return UIInterfaceOrientationMaskAll;
    }
    return UIInterfaceOrientationMaskAllButUpsideDown;
}

- (void)applyRotationMode {
    if ([self respondsToSelector:@selector(setNeedsUpdateOfSupportedInterfaceOrientations)]) {
        [self performSelector:@selector(setNeedsUpdateOfSupportedInterfaceOrientations)];
    }
    NSInteger mode = [self rotationMode];
    UIWindowScene *scene = self.view.window.windowScene;
    if (scene != nil && mode != 0 && [scene respondsToSelector:@selector(requestGeometryUpdateWithPreferences:errorHandler:)]) {
        Class preferencesClass = NSClassFromString(@"UIWindowSceneGeometryPreferencesIOS");
        if (preferencesClass != nil) {
            UIWindowSceneGeometryPreferencesIOS *preferences = [(UIWindowSceneGeometryPreferencesIOS *)[preferencesClass alloc] initWithInterfaceOrientations:[self supportedInterfaceOrientations]];
            [scene requestGeometryUpdateWithPreferences:preferences errorHandler:^(NSError *error) {
            }];
        }
    } else if (mode == 1) {
        [[UIDevice currentDevice] setValue:@(UIDeviceOrientationLandscapeLeft) forKey:@"orientation"];
        [UIViewController attemptRotationToDeviceOrientation];
    } else if (mode == 2) {
        [[UIDevice currentDevice] setValue:@(UIDeviceOrientationPortrait) forKey:@"orientation"];
        [UIViewController attemptRotationToDeviceOrientation];
    } else {
        [UIViewController attemptRotationToDeviceOrientation];
    }
}

- (UIButton *)overlayButtonWithTitle:(NSString *)title {
    UIButton *button = [UIButton buttonWithType:UIButtonTypeCustom];
    [button setTitle:title forState:UIControlStateNormal];
    [button setTitleColor:ldColor(0x1C1C1E) forState:UIControlStateNormal];
    button.titleLabel.font = [UIFont systemFontOfSize:13 weight:UIFontWeightSemibold];
    button.backgroundColor = ldColor(0xF2F2F7);
    button.layer.cornerRadius = 8.0;
    button.translatesAutoresizingMaskIntoConstraints = NO;
    [button.heightAnchor constraintEqualToConstant:34.0].active = YES;
    return button;
}

- (void)buildUI {
    self.videoLayer = [AVSampleBufferDisplayLayer layer];
    self.videoLayer.videoGravity = AVLayerVideoGravityResizeAspect;
    self.videoLayer.frame = self.view.bounds;
    self.videoLayer.backgroundColor = [UIColor blackColor].CGColor;
    self.videoLayer.hidden = YES;

    self.remoteView = [[RemoteView alloc] initWithFrame:CGRectZero];
    self.remoteView.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:self.remoteView];
    [NSLayoutConstraint activateConstraints:@[
        [self.remoteView.topAnchor constraintEqualToAnchor:self.view.topAnchor],
        [self.remoteView.leadingAnchor constraintEqualToAnchor:self.view.leadingAnchor],
        [self.remoteView.trailingAnchor constraintEqualToAnchor:self.view.trailingAnchor],
        [self.remoteView.bottomAnchor constraintEqualToAnchor:self.view.bottomAnchor],
    ]];
    [self.view.layer insertSublayer:self.videoLayer above:self.remoteView.layer];

    self.topBar = [[UIView alloc] init];
    self.topBar.backgroundColor = [UIColor colorWithWhite:1.0 alpha:0.96];
    self.topBar.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:self.topBar];
    [NSLayoutConstraint activateConstraints:@[
        [self.topBar.topAnchor constraintEqualToAnchor:self.view.topAnchor],
        [self.topBar.leadingAnchor constraintEqualToAnchor:self.view.leadingAnchor],
        [self.topBar.trailingAnchor constraintEqualToAnchor:self.view.trailingAnchor],
    ]];

    UIStackView *rows = [[UIStackView alloc] init];
    rows.axis = UILayoutConstraintAxisVertical;
    rows.spacing = 6.0;
    rows.translatesAutoresizingMaskIntoConstraints = NO;
    [self.topBar addSubview:rows];
    self.rowsTrailingConstraint = [rows.trailingAnchor constraintEqualToAnchor:self.topBar.trailingAnchor constant:-12.0];
    [NSLayoutConstraint activateConstraints:@[
        [rows.topAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.topAnchor constant:6.0],
        [rows.leadingAnchor constraintEqualToAnchor:self.topBar.leadingAnchor constant:104.0],
        self.rowsTrailingConstraint,
        [rows.bottomAnchor constraintEqualToAnchor:self.topBar.bottomAnchor constant:-8.0],
    ]];

    UIStackView *row1 = [[UIStackView alloc] init];
    row1.axis = UILayoutConstraintAxisHorizontal;
    row1.alignment = UIStackViewAlignmentCenter;
    row1.spacing = 8.0;
    self.hostTitleLabel = [[UILabel alloc] init];
    self.hostTitleLabel.text = @"电脑";
    self.hostTitleLabel.textColor = ldColor(0x1C1C1E);
    self.hostTitleLabel.font = [UIFont systemFontOfSize:16 weight:UIFontWeightBold];
    self.hostTitleLabel.lineBreakMode = NSLineBreakByTruncatingTail;
    [self.hostTitleLabel setContentHuggingPriority:UILayoutPriorityDefaultLow forAxis:UILayoutConstraintAxisHorizontal];
    [row1 addArrangedSubview:self.hostTitleLabel];
    self.modeBadgeLabel = [[UILabel alloc] init];
    self.modeBadgeLabel.textAlignment = NSTextAlignmentCenter;
    self.modeBadgeLabel.font = [UIFont systemFontOfSize:12 weight:UIFontWeightBold];
    self.modeBadgeLabel.layer.cornerRadius = 13.0;
    self.modeBadgeLabel.layer.masksToBounds = YES;
    [self.modeBadgeLabel.widthAnchor constraintEqualToConstant:78.0].active = YES;
    [self.modeBadgeLabel.heightAnchor constraintEqualToConstant:26.0].active = YES;
    [row1 addArrangedSubview:self.modeBadgeLabel];
    UIView *spacer1 = [[UIView alloc] init];
    [spacer1 setContentHuggingPriority:UILayoutPriorityDefaultLow forAxis:UILayoutConstraintAxisHorizontal];
    [row1 addArrangedSubview:spacer1];
    self.collapseButton = [self overlayButtonWithTitle:@"收起"];
    [self.collapseButton.widthAnchor constraintEqualToConstant:44.0].active = YES;
    [self.collapseButton addTarget:self action:@selector(collapseTopBar) forControlEvents:UIControlEventTouchUpInside];
    [row1 addArrangedSubview:self.collapseButton];
    [rows addArrangedSubview:row1];

    self.disconnectButton = [self overlayButtonWithTitle:@"退出远控"];
    self.disconnectButton.backgroundColor = ldColor(0xFF3B30);
    [self.disconnectButton.widthAnchor constraintEqualToConstant:84.0].active = YES;
    [self.disconnectButton addTarget:self action:@selector(disconnectAndFinish) forControlEvents:UIControlEventTouchUpInside];
    [self.view addSubview:self.disconnectButton];
    [NSLayoutConstraint activateConstraints:@[
        [self.disconnectButton.topAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.topAnchor constant:6.0],
        [self.disconnectButton.leadingAnchor constraintEqualToAnchor:self.view.leadingAnchor constant:12.0],
    ]];

    self.expandButton = [self overlayButtonWithTitle:@"展开"];
    self.expandButton.backgroundColor = [UIColor colorWithWhite:1.0 alpha:0.94];
    self.expandButton.hidden = YES;
    [self.expandButton.widthAnchor constraintEqualToConstant:58.0].active = YES;
    [self.expandButton addTarget:self action:@selector(expandTopBar) forControlEvents:UIControlEventTouchUpInside];
    [self.view addSubview:self.expandButton];
    [NSLayoutConstraint activateConstraints:@[
        [self.expandButton.topAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.topAnchor constant:6.0],
        [self.expandButton.trailingAnchor constraintEqualToAnchor:self.view.trailingAnchor constant:-12.0],
    ]];

    UIStackView *row2 = [[UIStackView alloc] init];
    row2.axis = UILayoutConstraintAxisHorizontal;
    row2.alignment = UIStackViewAlignmentCenter;
    row2.spacing = 8.0;
    self.statsLabel = [[UILabel alloc] init];
    self.statsLabel.text = @"已连接";
    self.statsLabel.textColor = ldColor(0x8E8E93);
    self.statsLabel.font = [UIFont systemFontOfSize:12 weight:UIFontWeightRegular];
    self.statsLabel.adjustsFontSizeToFitWidth = YES;
    self.statsLabel.minimumScaleFactor = 0.7;
    [self.statsLabel setContentHuggingPriority:UILayoutPriorityDefaultLow forAxis:UILayoutConstraintAxisHorizontal];
    [self.statsLabel setContentCompressionResistancePriority:UILayoutPriorityDefaultLow forAxis:UILayoutConstraintAxisHorizontal];
    [row2 addArrangedSubview:self.statsLabel];
    self.zoomButton = [self overlayButtonWithTitle:@"缩放"];
    NSLayoutConstraint *zoomWidth = [self.zoomButton.widthAnchor constraintEqualToConstant:58.0];
    [self.zoomButton addTarget:self action:@selector(showZoomMenu) forControlEvents:UIControlEventTouchUpInside];
    [row2 addArrangedSubview:self.zoomButton];
    self.keyboardButton = [self overlayButtonWithTitle:@"键盘"];
    NSLayoutConstraint *keyboardWidth = [self.keyboardButton.widthAnchor constraintEqualToConstant:58.0];
    [self.keyboardButton addTarget:self action:@selector(showKeyboardInput) forControlEvents:UIControlEventTouchUpInside];
    [row2 addArrangedSubview:self.keyboardButton];
    self.toolsButton = [self overlayButtonWithTitle:@"工具"];
    NSLayoutConstraint *toolsWidth = [self.toolsButton.widthAnchor constraintEqualToConstant:58.0];
    [self.toolsButton addTarget:self action:@selector(showTools) forControlEvents:UIControlEventTouchUpInside];
    [row2 addArrangedSubview:self.toolsButton];
    self.row2ButtonWidthConstraints = @[zoomWidth, keyboardWidth, toolsWidth];
    [NSLayoutConstraint activateConstraints:self.row2ButtonWidthConstraints];
    [rows addArrangedSubview:row2];

    self.hintContainer = [[UIView alloc] init];
    self.hintContainer.backgroundColor = [UIColor colorWithWhite:1.0 alpha:0.96];
    self.hintContainer.layer.cornerRadius = 12.0;
    self.hintContainer.translatesAutoresizingMaskIntoConstraints = NO;
    self.hintContainer.hidden = YES;
    self.hintContainer.userInteractionEnabled = NO;
    [self.view addSubview:self.hintContainer];
    self.hintLabel = [[UILabel alloc] init];
    self.hintLabel.textColor = ldColor(0x1C1C1E);
    self.hintLabel.font = [UIFont systemFontOfSize:13 weight:UIFontWeightMedium];
    self.hintLabel.numberOfLines = 0;
    self.hintLabel.textAlignment = NSTextAlignmentCenter;
    self.hintLabel.translatesAutoresizingMaskIntoConstraints = NO;
    [self.hintContainer addSubview:self.hintLabel];
    [NSLayoutConstraint activateConstraints:@[
        [self.hintLabel.topAnchor constraintEqualToAnchor:self.hintContainer.topAnchor constant:8.0],
        [self.hintLabel.bottomAnchor constraintEqualToAnchor:self.hintContainer.bottomAnchor constant:-8.0],
        [self.hintLabel.leadingAnchor constraintEqualToAnchor:self.hintContainer.leadingAnchor constant:14.0],
        [self.hintLabel.trailingAnchor constraintEqualToAnchor:self.hintContainer.trailingAnchor constant:-14.0],
        [self.hintContainer.centerXAnchor constraintEqualToAnchor:self.view.centerXAnchor],
        [self.hintContainer.bottomAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.bottomAnchor constant:-16.0],
        [self.hintContainer.leadingAnchor constraintGreaterThanOrEqualToAnchor:self.view.leadingAnchor constant:20.0],
        [self.hintContainer.trailingAnchor constraintLessThanOrEqualToAnchor:self.view.trailingAnchor constant:-20.0],
    ]];

    [self buildKeyboardBar];
    [self buildNetPanel];
    [self buildBottomBar];

    self.keyboardField = [[LDKeyboardField alloc] initWithFrame:CGRectMake(0, 0, 1, 1)];
    self.keyboardField.alpha = 0.01;
    self.keyboardField.backgroundColor = [UIColor clearColor];
    self.keyboardField.textColor = [UIColor clearColor];
    self.keyboardField.tintColor = [UIColor clearColor];
    self.keyboardField.autocorrectionType = UITextAutocorrectionTypeNo;
    self.keyboardField.autocapitalizationType = UITextAutocapitalizationTypeNone;
    self.keyboardField.spellCheckingType = UITextSpellCheckingTypeNo;
    self.keyboardField.keyboardType = UIKeyboardTypeDefault;
    self.keyboardField.returnKeyType = UIReturnKeyDone;
    self.keyboardField.enablesReturnKeyAutomatically = NO;
    self.keyboardField.delegate = self;
    [self.view addSubview:self.keyboardField];
    __weak typeof(self) weakKeyboardSelf = self;
    self.keyboardField.onBackspace = ^{
        typeof(self) strongSelf = weakKeyboardSelf;
        if (strongSelf == nil) {
            return;
        }
        if ([strongSelf.mode isEqualToString:@"control"]) {
            [[LanDeskSession sharedSession] sendKey:@"tap" key:@"backspace"];
        }
    };
    [self.keyboardField addTarget:self action:@selector(keyboardFieldChanged:) forControlEvents:UIControlEventEditingChanged];
}

- (void)buildNetPanel {
    self.netPanel = [[UIView alloc] init];
    self.netPanel.backgroundColor = [UIColor clearColor];
    self.netPanel.translatesAutoresizingMaskIntoConstraints = NO;
    self.netPanel.hidden = YES;
    [self.view addSubview:self.netPanel];

    UIStackView *stack = [[UIStackView alloc] init];
    stack.axis = UILayoutConstraintAxisVertical;
    stack.alignment = UIStackViewAlignmentLeading;
    stack.spacing = 4.0;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    [self.netPanel addSubview:stack];

    self.netLabel = [[UILabel alloc] init];
    self.netLabel.textColor = [UIColor whiteColor];
    self.netLabel.font = [UIFont systemFontOfSize:12 weight:UIFontWeightRegular];
    self.netLabel.numberOfLines = 0;
    self.netLabel.layer.shadowColor = [UIColor blackColor].CGColor;
    self.netLabel.layer.shadowOpacity = 0.85;
    self.netLabel.layer.shadowRadius = 2.0;
    self.netLabel.layer.shadowOffset = CGSizeMake(0.0, 1.0);
    self.netLabel.layer.masksToBounds = NO;
    self.netLabel.userInteractionEnabled = NO;
    [stack addArrangedSubview:self.netLabel];

    self.netWarnLabel = [[UILabel alloc] init];
    self.netWarnLabel.textColor = ldColor(0xFFD60A);
    self.netWarnLabel.font = [UIFont systemFontOfSize:12 weight:UIFontWeightBold];
    self.netWarnLabel.numberOfLines = 0;
    self.netWarnLabel.hidden = YES;
    self.netWarnLabel.layer.shadowColor = [UIColor blackColor].CGColor;
    self.netWarnLabel.layer.shadowOpacity = 0.85;
    self.netWarnLabel.layer.shadowRadius = 2.0;
    self.netWarnLabel.layer.shadowOffset = CGSizeMake(0.0, 1.0);
    self.netWarnLabel.layer.masksToBounds = NO;
    self.netWarnLabel.userInteractionEnabled = NO;
    [stack addArrangedSubview:self.netWarnLabel];

    self.netLowerButton = [UIButton buttonWithType:UIButtonTypeCustom];
    [self.netLowerButton setTitle:@"降低画质" forState:UIControlStateNormal];
    [self.netLowerButton setTitleColor:ldColor(0x7DD3FC) forState:UIControlStateNormal];
    self.netLowerButton.titleLabel.font = [UIFont systemFontOfSize:12 weight:UIFontWeightBold];
    self.netLowerButton.backgroundColor = [UIColor clearColor];
    self.netLowerButton.hidden = YES;
    self.netLowerButton.translatesAutoresizingMaskIntoConstraints = NO;
    [self.netLowerButton addTarget:self action:@selector(lowerQualityFromPanel) forControlEvents:UIControlEventTouchUpInside];
    [self.netLowerButton.heightAnchor constraintEqualToConstant:26.0].active = YES;
    [self.netLowerButton.widthAnchor constraintGreaterThanOrEqualToConstant:72.0].active = YES;
    [stack addArrangedSubview:self.netLowerButton];

    self.netPanelTopConstraint = [self.netPanel.topAnchor constraintEqualToAnchor:self.view.topAnchor constant:60.0];
    [NSLayoutConstraint activateConstraints:@[
        self.netPanelTopConstraint,
        [self.netPanel.centerXAnchor constraintEqualToAnchor:self.view.centerXAnchor],
        [self.netPanel.leadingAnchor constraintGreaterThanOrEqualToAnchor:self.view.leadingAnchor constant:12.0],
        [self.netPanel.trailingAnchor constraintLessThanOrEqualToAnchor:self.view.trailingAnchor constant:-12.0],
        [stack.topAnchor constraintEqualToAnchor:self.netPanel.topAnchor],
        [stack.leadingAnchor constraintEqualToAnchor:self.netPanel.leadingAnchor],
        [stack.trailingAnchor constraintEqualToAnchor:self.netPanel.trailingAnchor],
        [stack.bottomAnchor constraintEqualToAnchor:self.netPanel.bottomAnchor],
    ]];
}

- (NSString *)qualityLabelForNet:(NSString *)quality {
    if ([quality isEqualToString:@"original"]) return @"原画";
    if ([quality isEqualToString:@"ultra"]) return @"超清";
    if ([quality isEqualToString:@"high"]) return @"清晰";
    if ([quality isEqualToString:@"medium"]) return @"均衡";
    if ([quality isEqualToString:@"low"]) return @"流畅";
    if ([quality isEqualToString:@"custom"]) return @"自定义";
    return quality.length > 0 ? quality : @"";
}

- (void)updateNetPanelText {
    self.netLabel.text = [NSString stringWithFormat:@"延迟 %.0f ms · %.0f FPS · %.0f KB/s · %.1f Mbps · 丢帧 %ld · 画质 %@",
                          self.latencyMs, self.netFps, self.netKbps, self.netKbps * 8.0 / 1024.0, (long)self.netDropped, [self qualityLabelForNet:self.netQuality]];
}

- (void)showNetPanelWithDuration:(NSTimeInterval)duration {
    [self updateNetPanelText];
    self.netPanel.hidden = NO;
    [self.view bringSubviewToFront:self.netPanel];
    [self.netHideTimer invalidate];
    self.netHideTimer = nil;
    if (duration > 0.0) {
        self.netHideTimer = [NSTimer scheduledTimerWithTimeInterval:duration target:self selector:@selector(hideNetPanelIfStable) userInfo:nil repeats:NO];
    }
}

- (void)hideNetPanelIfStable {
    self.netHideTimer = nil;
    self.netPanel.hidden = YES;
}

- (void)updateNetStatus {
    if (self.netPanel == nil) {
        return;
    }
    BOOL unstable = self.latencyMs > 120.0
        || (self.netTargetFps > 0 && self.netFps > 0.0 && self.netFps < self.netTargetFps * 0.55)
        || self.netDropped >= 3;
    BOOL wasUnstable = self.netUnstableCount > 0;
    if (unstable) {
        self.netUnstableCount += 1;
        self.netWarnLabel.text = self.netUnstableCount >= 3 ? @"网络持续卡顿，建议降低画质" : @"网络不稳定，建议降低画质";
        self.netWarnLabel.hidden = NO;
        self.netLowerButton.hidden = self.netUnstableCount < 3;
        if (!wasUnstable || self.netUnstableCount == 3) {
            [self showNetPanelWithDuration:5.0];
        }
    } else {
        self.netUnstableCount = 0;
        self.netWarnLabel.hidden = YES;
        self.netLowerButton.hidden = YES;
        if (!self.netPanel.hidden) {
            [self showNetPanelWithDuration:5.0];
        }
    }
}

- (void)lowerQualityFromPanel {
    NSArray<NSString *> *order = @[@"original", @"ultra", @"high", @"medium", @"low"];
    NSInteger index = [order indexOfObject:self.netQuality];
    if (index == NSNotFound) {
        index = 1;
    }
    NSString *target = order[MIN((NSInteger)order.count - 1, index + 1)];
    self.netQuality = target;
    [[LanDeskSession sharedSession] setVideoQuality:target];
    [self showHint:[NSString stringWithFormat:@"已降低画质：%@", [self qualityLabelForNet:target]]];
    [self showNetPanelWithDuration:5.0];
}

- (UIButton *)keyboardBarButtonWithTitle:(NSString *)title primary:(BOOL)primary {
    UIButton *button = [UIButton buttonWithType:UIButtonTypeCustom];
    [button setTitle:title forState:UIControlStateNormal];
    [button setTitleColor:primary ? ldColor(0xFFFFFF) : ldColor(0x1C1C1E) forState:UIControlStateNormal];
    button.titleLabel.font = [UIFont systemFontOfSize:13 weight:UIFontWeightSemibold];
    button.backgroundColor = primary ? ldColor(0x0A84FF) : ldColor(0xF2F2F7);
    button.layer.cornerRadius = 8.0;
    button.translatesAutoresizingMaskIntoConstraints = NO;
    [button.heightAnchor constraintEqualToConstant:34.0].active = YES;
    return button;
}

- (LDKeyButton *)shortcutButtonWithTitle:(NSString *)title key:(NSString *)key {
    LDKeyButton *button = [LDKeyButton buttonWithType:UIButtonTypeCustom];
    button.keyName = key;
    button.modifierKey = NO;
    [button setTitle:title forState:UIControlStateNormal];
    [button setTitleColor:ldColor(0x1C1C1E) forState:UIControlStateNormal];
    button.titleLabel.font = [UIFont systemFontOfSize:12 weight:UIFontWeightSemibold];
    button.titleLabel.adjustsFontSizeToFitWidth = YES;
    button.titleLabel.minimumScaleFactor = 0.6;
    button.backgroundColor = ldColor(0xF2F2F7);
    button.layer.cornerRadius = 7.0;
    button.layer.borderWidth = 1.0;
    button.layer.borderColor = ldColor(0xE5E5EA).CGColor;
    button.translatesAutoresizingMaskIntoConstraints = NO;
    [button.heightAnchor constraintEqualToConstant:34.0].active = YES;
    [button.widthAnchor constraintGreaterThanOrEqualToConstant:46.0].active = YES;
    [button addTarget:self action:@selector(shortcutTapped:) forControlEvents:UIControlEventTouchUpInside];
    return button;
}

- (void)buildKeyboardBar {
    self.keyboardBar = [[UIView alloc] init];
    self.keyboardBar.backgroundColor = [UIColor colorWithWhite:0.97 alpha:0.98];
    self.keyboardBar.translatesAutoresizingMaskIntoConstraints = NO;
    self.keyboardBar.hidden = YES;
    [self.view addSubview:self.keyboardBar];

    UIStackView *barStack = [[UIStackView alloc] init];
    barStack.axis = UILayoutConstraintAxisVertical;
    barStack.spacing = 6.0;
    barStack.translatesAutoresizingMaskIntoConstraints = NO;
    [self.keyboardBar addSubview:barStack];

    UIStackView *modeRow = [[UIStackView alloc] init];
    modeRow.axis = UILayoutConstraintAxisHorizontal;
    modeRow.distribution = UIStackViewDistributionFillEqually;
    modeRow.spacing = 6.0;
    self.kbPhoneButton = [self keyboardBarButtonWithTitle:@"手机键盘" primary:YES];
    [self.kbPhoneButton addTarget:self action:@selector(showKeyboardInput) forControlEvents:UIControlEventTouchUpInside];
    self.kbPcButton = [self keyboardBarButtonWithTitle:@"电脑键盘" primary:NO];
    [self.kbPcButton addTarget:self action:@selector(showPcKeyboard) forControlEvents:UIControlEventTouchUpInside];
    self.kbCloseButton = [self keyboardBarButtonWithTitle:@"收起" primary:NO];
    [self.kbCloseButton addTarget:self action:@selector(dismissKeyboardInput) forControlEvents:UIControlEventTouchUpInside];
    [modeRow addArrangedSubview:self.kbPhoneButton];
    [modeRow addArrangedSubview:self.kbPcButton];
    [modeRow addArrangedSubview:self.kbCloseButton];
    [barStack addArrangedSubview:modeRow];

    self.kbShortcutScroll = [[UIScrollView alloc] init];
    self.kbShortcutScroll.translatesAutoresizingMaskIntoConstraints = NO;
    self.kbShortcutScroll.showsHorizontalScrollIndicator = NO;
    self.kbShortcutScroll.alwaysBounceHorizontal = YES;
    [self.keyboardBar addSubview:self.kbShortcutScroll];

    self.kbShortcutRow = [[UIStackView alloc] init];
    self.kbShortcutRow.axis = UILayoutConstraintAxisHorizontal;
    self.kbShortcutRow.spacing = 6.0;
    self.kbShortcutRow.translatesAutoresizingMaskIntoConstraints = NO;
    [self.kbShortcutScroll addSubview:self.kbShortcutRow];

    NSArray<NSArray<NSString *> *> *shortcuts = @[
        @[@"退出键", @"esc"],
        @[@"制表键", @"tab"],
        @[@"复制", @"combo:ctrl+c"],
        @[@"粘贴", @"combo:ctrl+v"],
        @[@"撤销", @"combo:ctrl+z"],
        @[@"←", @"left"],
        @[@"↑", @"up"],
        @[@"↓", @"down"],
        @[@"→", @"right"],
        @[@"开始键", @"win"],
        @[@"切换窗口", @"combo:alt+tab"],
    ];
    for (NSArray<NSString *> *item in shortcuts) {
        [self.kbShortcutRow addArrangedSubview:[self shortcutButtonWithTitle:item[0] key:item[1]]];
    }

    self.keyboardBarBottomConstraint = [self.keyboardBar.bottomAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.bottomAnchor];
    [NSLayoutConstraint activateConstraints:@[
        [self.keyboardBar.leadingAnchor constraintEqualToAnchor:self.view.leadingAnchor],
        [self.keyboardBar.trailingAnchor constraintEqualToAnchor:self.view.trailingAnchor],
        self.keyboardBarBottomConstraint,
        [barStack.topAnchor constraintEqualToAnchor:self.keyboardBar.topAnchor constant:6.0],
        [barStack.leadingAnchor constraintEqualToAnchor:self.keyboardBar.leadingAnchor constant:8.0],
        [barStack.trailingAnchor constraintEqualToAnchor:self.keyboardBar.trailingAnchor constant:-8.0],
        [barStack.bottomAnchor constraintEqualToAnchor:self.keyboardBar.bottomAnchor constant:-6.0],
        [self.kbShortcutScroll.heightAnchor constraintEqualToConstant:34.0],
        [self.kbShortcutRow.topAnchor constraintEqualToAnchor:self.kbShortcutScroll.contentLayoutGuide.topAnchor],
        [self.kbShortcutRow.bottomAnchor constraintEqualToAnchor:self.kbShortcutScroll.contentLayoutGuide.bottomAnchor],
        [self.kbShortcutRow.leadingAnchor constraintEqualToAnchor:self.kbShortcutScroll.contentLayoutGuide.leadingAnchor],
        [self.kbShortcutRow.trailingAnchor constraintEqualToAnchor:self.kbShortcutScroll.contentLayoutGuide.trailingAnchor],
        [self.kbShortcutRow.heightAnchor constraintEqualToAnchor:self.kbShortcutScroll.frameLayoutGuide.heightAnchor],
    ]];
}

- (void)keyboardWillChangeFrame:(NSNotification *)notification {
    if (!self.phoneKeyboardActive) {
        return;
    }
    CGRect endFrame = [notification.userInfo[UIKeyboardFrameEndUserInfoKey] CGRectValue];
    CGRect inView = [self.view convertRect:endFrame fromView:nil];
    CGFloat safeBottom = self.view.bounds.size.height - self.view.safeAreaInsets.bottom;
    CGFloat overlap = MAX(0.0, safeBottom - inView.origin.y);
    self.keyboardBarBottomConstraint.constant = -overlap;
    NSTimeInterval duration = [notification.userInfo[UIKeyboardAnimationDurationUserInfoKey] doubleValue];
    [UIView animateWithDuration:duration animations:^{
        [self.view layoutIfNeeded];
    }];
}

- (void)keyboardWillHide:(NSNotification *)notification {
    self.keyboardBarBottomConstraint.constant = 0.0;
    if (self.phoneKeyboardActive) {
        self.phoneKeyboardActive = NO;
        self.keyboardBar.hidden = YES;
    }
    [self.view layoutIfNeeded];
}

- (void)shortcutTapped:(LDKeyButton *)button {
    if (![self.mode isEqualToString:@"control"]) {
        [self showHint:@"当前为仅观看模式，无法操作电脑"];
        return;
    }
    NSString *key = button.keyName;
    if ([key hasPrefix:@"combo:"]) {
        NSString *rest = [key substringFromIndex:6];
        NSArray<NSString *> *parts = [rest componentsSeparatedByString:@"+"];
        [[LanDeskSession sharedSession] sendCombo:parts];
    } else {
        [[LanDeskSession sharedSession] sendKey:@"tap" key:key];
    }
}

- (void)viewWillDisappear:(BOOL)animated {
    [super viewWillDisappear:animated];
    [self.keyboardField resignFirstResponder];
}

- (void)applyInfo:(LDHelloInfo *)info {
    self.mode = [info.mode isEqualToString:@"control"] ? @"control" : @"view";
    self.currentFps = [LanDeskSession normalizeFps:info.fps];
    self.hostTitleLabel.text = info.hostName.length > 0 ? info.hostName : @"电脑";
    self.remoteView.controlEnabled = [self.mode isEqualToString:@"control"];
    if ([info.codec isEqualToString:@"h264"] && info.frameW > 0 && info.frameH > 0) {
        self.videoLayer.hidden = NO;
        [self.remoteView setVideoActive:YES size:CGSizeMake(info.frameW, info.frameH)];
    } else if (![info.codec isEqualToString:@"h264"]) {
        self.videoLayer.hidden = YES;
        [self.remoteView setVideoActive:NO size:CGSizeZero];
    }
    self.remoteView.cursorX = info.cursorX;
    self.remoteView.cursorY = info.cursorY;
    self.remoteView.cursorVisible = info.cursorVisible;
    self.remoteView.cursorRelative = info.cursorRelative;
    self.gameMode = info.gameMode;
    self.gamepadAvailable = info.gamepadAvailable;
    if (info.targetFps > 0) {
        self.netTargetFps = info.targetFps;
    }
    if (info.quality.length > 0) {
        self.netQuality = info.quality;
    }
    if (!self.netInitialShown) {
        self.netInitialShown = YES;
        [self showNetPanelWithDuration:5.0];
    }
    [self updateModeBadge];
    if ([self.mode isEqualToString:@"view"]) {
        if ([info.requestedMode isEqualToString:@"control"] && info.modeReason.length > 0) {
            [self showHint:[NSString stringWithFormat:@"已降为仅观看：%@", info.modeReason] duration:5.0];
        } else {
            [self showHint:@"仅观看模式：不会向电脑发送任何操作" duration:5.0];
        }
    }
}

- (void)updateModeBadge {
    if ([self.mode isEqualToString:@"control"]) {
        self.modeBadgeLabel.text = @"控制模式";
        self.modeBadgeLabel.backgroundColor = ldColor(0x34C759);
        self.modeBadgeLabel.textColor = ldColor(0xFFFFFF);
    } else {
        self.modeBadgeLabel.text = @"仅观看模式";
        self.modeBadgeLabel.backgroundColor = ldColor(0x0A84FF);
        self.modeBadgeLabel.textColor = ldColor(0xFFFFFF);
    }
}

- (void)showHint:(NSString *)text {
    [self showHint:text duration:4.0];
}

- (void)showHint:(NSString *)text duration:(NSTimeInterval)duration {
    if (text.length == 0) {
        return;
    }
    self.hintLabel.text = text;
    self.hintContainer.hidden = NO;
    [self.hintTimer invalidate];
    self.hintTimer = [NSTimer scheduledTimerWithTimeInterval:duration target:self selector:@selector(hideHint) userInfo:nil repeats:NO];
}

- (void)hideHint {
    self.hintTimer = nil;
    self.hintContainer.hidden = YES;
}

- (void)popViewer {
    if (self.navigationController != nil && self.navigationController.topViewController == self) {
        [self.navigationController popViewControllerAnimated:YES];
    } else {
        [self dismissViewControllerAnimated:YES completion:nil];
    }
}

- (void)disconnectAndFinish {
    if (self.finishing) {
        return;
    }
    self.finishing = YES;
    [self.hintTimer invalidate];
    [self.pingTimer invalidate];
    self.pingTimer = nil;
    [self.netHideTimer invalidate];
    self.netHideTimer = nil;
    [self.keyboardField resignFirstResponder];
    [[LanDeskSession sharedSession] disconnect];
    [self popViewer];
}

- (void)showDisconnectedDialog:(NSString *)message {
    NSString *text = message.length > 0 ? message : @"与电脑的连接已断开";
    UIAlertController *alert = [UIAlertController alertControllerWithTitle:@"连接已断开" message:text preferredStyle:UIAlertControllerStyleAlert];
    [alert addAction:[UIAlertAction actionWithTitle:@"返回" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
        [self popViewer];
    }]];
    [self presentViewController:alert animated:YES completion:nil];
}

- (void)applyRemoteClipboard:(NSString *)text {
    if (text.length == 0 || [text isEqualToString:self.lastClipboard]) {
        return;
    }
    self.lastClipboard = text;
    [UIPasteboard generalPasteboard].string = text;
    [self showHint:@"已同步电脑剪贴板，可在本机粘贴"];
}

- (void)pasteboardChanged:(NSNotification *)notification {
    if (![NSThread isMainThread]) {
        dispatch_async(dispatch_get_main_queue(), ^{
            [self pasteboardChanged:notification];
        });
        return;
    }
    if (self.finishing) {
        return;
    }
    NSString *text = [UIPasteboard generalPasteboard].string;
    if (text.length == 0 || [text isEqualToString:self.lastClipboard]) {
        return;
    }
    self.lastClipboard = text;
    if ([self.mode isEqualToString:@"control"]) {
        [[LanDeskSession sharedSession] sendClipboard:text];
        [self showHint:@"已同步本机剪贴板到电脑"];
    }
}

- (UIView *)bottomBarItemWithTitle:(NSString *)title image:(NSString *)imageName action:(SEL)action {
    UIView *item = [[UIView alloc] init];
    item.translatesAutoresizingMaskIntoConstraints = NO;
    UIImageView *icon = [[UIImageView alloc] init];
    UIImage *image = [UIImage systemImageNamed:imageName];
    if (image == nil) {
        image = [UIImage systemImageNamed:@"square.grid.2x2"];
    }
    icon.image = image;
    icon.tintColor = [UIColor whiteColor];
    icon.contentMode = UIViewContentModeScaleAspectFit;
    icon.translatesAutoresizingMaskIntoConstraints = NO;
    [item addSubview:icon];
    UILabel *label = [[UILabel alloc] init];
    label.text = title;
    label.textColor = [UIColor whiteColor];
    label.font = [UIFont systemFontOfSize:11 weight:UIFontWeightMedium];
    label.textAlignment = NSTextAlignmentCenter;
    label.translatesAutoresizingMaskIntoConstraints = NO;
    [item addSubview:label];
    UIButton *button = [UIButton buttonWithType:UIButtonTypeCustom];
    button.translatesAutoresizingMaskIntoConstraints = NO;
    [button addTarget:self action:action forControlEvents:UIControlEventTouchUpInside];
    [item addSubview:button];
    [NSLayoutConstraint activateConstraints:@[
        [icon.topAnchor constraintEqualToAnchor:item.topAnchor constant:4.0],
        [icon.centerXAnchor constraintEqualToAnchor:item.centerXAnchor],
        [icon.widthAnchor constraintEqualToConstant:24.0],
        [icon.heightAnchor constraintEqualToConstant:24.0],
        [label.topAnchor constraintEqualToAnchor:icon.bottomAnchor constant:4.0],
        [label.leadingAnchor constraintEqualToAnchor:item.leadingAnchor constant:2.0],
        [label.trailingAnchor constraintEqualToAnchor:item.trailingAnchor constant:-2.0],
        [button.topAnchor constraintEqualToAnchor:item.topAnchor],
        [button.leadingAnchor constraintEqualToAnchor:item.leadingAnchor],
        [button.trailingAnchor constraintEqualToAnchor:item.trailingAnchor],
        [button.bottomAnchor constraintEqualToAnchor:item.bottomAnchor],
    ]];
    return item;
}

- (void)buildBottomBar {
    self.bottomBar = [[UIView alloc] init];
    self.bottomBar.backgroundColor = [UIColor colorWithWhite:0.0 alpha:0.92];
    self.bottomBar.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:self.bottomBar];
    UIStackView *stack = [[UIStackView alloc] init];
    stack.axis = UILayoutConstraintAxisHorizontal;
    stack.distribution = UIStackViewDistributionFillEqually;
    stack.alignment = UIStackViewAlignmentFill;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    [self.bottomBar addSubview:stack];
    [stack addArrangedSubview:[self bottomBarItemWithTitle:@"展开所有窗口" image:@"square.grid.2x2" action:@selector(bottomTaskViewTapped)]];
    [stack addArrangedSubview:[self bottomBarItemWithTitle:@"显示桌面" image:@"desktopcomputer" action:@selector(bottomShowDesktopTapped)]];
    [stack addArrangedSubview:[self bottomBarItemWithTitle:@"键盘" image:@"keyboard" action:@selector(bottomKeyboardTapped)]];
    [stack addArrangedSubview:[self bottomBarItemWithTitle:@"操作" image:@"slider.horizontal.3" action:@selector(bottomToolsTapped)]];
    [NSLayoutConstraint activateConstraints:@[
        [self.bottomBar.leadingAnchor constraintEqualToAnchor:self.view.leadingAnchor],
        [self.bottomBar.trailingAnchor constraintEqualToAnchor:self.view.trailingAnchor],
        [self.bottomBar.bottomAnchor constraintEqualToAnchor:self.view.bottomAnchor],
        [self.bottomBar.topAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.bottomAnchor constant:-64.0],
        [stack.topAnchor constraintEqualToAnchor:self.bottomBar.topAnchor constant:6.0],
        [stack.leadingAnchor constraintEqualToAnchor:self.bottomBar.leadingAnchor],
        [stack.trailingAnchor constraintEqualToAnchor:self.bottomBar.trailingAnchor],
        [stack.bottomAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.bottomAnchor constant:-4.0],
    ]];
}

- (void)bottomTaskViewTapped {
    if ([self.mode isEqualToString:@"control"]) {
        [[LanDeskSession sharedSession] sendCombo:@[@"win", @"tab"]];
    } else {
        [self showHint:@"仅观看模式无法操作远端"];
    }
}

- (void)bottomShowDesktopTapped {
    if ([self.mode isEqualToString:@"control"]) {
        [[LanDeskSession sharedSession] sendCombo:@[@"win", @"d"]];
    } else {
        [self showHint:@"仅观看模式无法操作远端"];
    }
}

- (void)bottomKeyboardTapped {
    [self showKeyboardInput];
}

- (void)bottomToolsTapped {
    [self showTools];
}

- (void)collapseTopBar {
    self.topBar.hidden = YES;
    self.expandButton.hidden = NO;
    [self.view bringSubviewToFront:self.expandButton];
    [self.view bringSubviewToFront:self.disconnectButton];
    [self.view setNeedsLayout];
    [self.view layoutIfNeeded];
    if (!self.netPanel.hidden) {
        [self.view bringSubviewToFront:self.netPanel];
    }
    [self setNeedsStatusBarAppearanceUpdate];
    [self setNeedsUpdateOfHomeIndicatorAutoHidden];
}

- (void)expandTopBar {
    self.topBar.hidden = NO;
    self.expandButton.hidden = YES;
    [self.view bringSubviewToFront:self.topBar];
    [self.view bringSubviewToFront:self.disconnectButton];
    [self.view setNeedsLayout];
    [self.view layoutIfNeeded];
    if (!self.netPanel.hidden) {
        [self.view bringSubviewToFront:self.netPanel];
    }
    [self setNeedsStatusBarAppearanceUpdate];
    [self setNeedsUpdateOfHomeIndicatorAutoHidden];
}

- (void)showKeyboardInput {
    if (![self.mode isEqualToString:@"control"]) {
        [self showHint:@"当前为仅观看模式，无法发送文字"];
        return;
    }
    self.phoneKeyboardActive = YES;
    self.keyboardBar.hidden = NO;
    [self.view bringSubviewToFront:self.keyboardBar];
    [self.keyboardField becomeFirstResponder];
    [self showHint:@"直接输入即可发送到电脑，点画面可收起键盘" duration:2.5];
}

- (void)dismissKeyboardInput {
    self.phoneKeyboardActive = NO;
    self.keyboardBar.hidden = YES;
    self.keyboardBarBottomConstraint.constant = 0.0;
    [self.keyboardField resignFirstResponder];
}

- (void)keyboardFieldChanged:(UITextField *)field {
    if (self.resettingKeyboardField) {
        return;
    }
    if (field.markedTextRange != nil) {
        return;
    }
    NSString *text = field.text;
    if (text.length == 0) {
        return;
    }
    if ([self.mode isEqualToString:@"control"]) {
        [[LanDeskSession sharedSession] sendText:text];
    }
    self.resettingKeyboardField = YES;
    field.text = @"";
    self.resettingKeyboardField = NO;
}

- (BOOL)textFieldShouldReturn:(UITextField *)textField {
    if (textField == self.keyboardField) {
        if ([self.mode isEqualToString:@"control"]) {
            [[LanDeskSession sharedSession] sendKey:@"tap" key:@"enter"];
        }
        return NO;
    }
    return YES;
}

- (void)showTools {
    BOOL canControl = [self.mode isEqualToString:@"control"];
    UIAlertController *sheet = [UIAlertController alertControllerWithTitle:@"远程工具" message:@"选择要执行的操作" preferredStyle:UIAlertControllerStyleActionSheet];
    __weak typeof(self) weakSelf = self;
    void (^add)(NSString *, BOOL, dispatch_block_t) = ^(NSString *title, BOOL enabled, dispatch_block_t handler) {
        UIAlertAction *action = [UIAlertAction actionWithTitle:title style:UIAlertActionStyleDefault handler:^(UIAlertAction *a) {
            handler();
        }];
        action.enabled = enabled;
        [sheet addAction:action];
    };
    add(@"键盘", canControl, ^{
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.35 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
            [weakSelf showKeyboardInput];
        });
    });
    add([NSString stringWithFormat:@"刷新率（当前 %ld FPS）", (long)self.currentFps], YES, ^{
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.35 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
            [weakSelf showFpsMenu];
        });
    });
    add(@"复制", canControl, ^{ [[LanDeskSession sharedSession] sendCombo:@[@"ctrl", @"c"]]; });
    add(@"粘贴", canControl, ^{ [[LanDeskSession sharedSession] sendCombo:@[@"ctrl", @"v"]]; });
    add(@"剪切", canControl, ^{ [[LanDeskSession sharedSession] sendCombo:@[@"ctrl", @"x"]]; });
    add(@"撤销", canControl, ^{ [[LanDeskSession sharedSession] sendCombo:@[@"ctrl", @"z"]]; });
    add(@"全选", canControl, ^{ [[LanDeskSession sharedSession] sendCombo:@[@"ctrl", @"a"]]; });
    add(@"保存", canControl, ^{ [[LanDeskSession sharedSession] sendCombo:@[@"ctrl", @"s"]]; });
    add(@"显示桌面", canControl, ^{ [[LanDeskSession sharedSession] sendCombo:@[@"win", @"d"]]; });
    add(@"文件资源管理器", canControl, ^{ [[LanDeskSession sharedSession] sendCombo:@[@"win", @"e"]]; });
    add(@"运行", canControl, ^{ [[LanDeskSession sharedSession] sendCombo:@[@"win", @"r"]]; });
    add(@"锁定电脑", canControl, ^{ [[LanDeskSession sharedSession] sendCombo:@[@"win", @"l"]]; });
    add(@"切换输入法", canControl, ^{ [[LanDeskSession sharedSession] sendCombo:@[@"win", @"space"]]; });
    add(@"关闭窗口", canControl, ^{ [[LanDeskSession sharedSession] sendCombo:@[@"alt", @"f4"]]; });
    add(@"截图", canControl, ^{ [[LanDeskSession sharedSession] sendKey:@"tap" key:@"printscreen"]; });
    add(@"任务管理器", canControl, ^{ [[LanDeskSession sharedSession] sendCombo:@[@"ctrl", @"shift", @"esc"]]; });
    add(@"切换窗口", canControl, ^{ [[LanDeskSession sharedSession] sendCombo:@[@"alt", @"tab"]]; });
    add(@"发送开始键", canControl, ^{
        [[LanDeskSession sharedSession] sendKey:@"tap" key:@"win"];
        [weakSelf showHint:@"已发送开始键"];
    });
    add(@"退出键", canControl, ^{ [[LanDeskSession sharedSession] sendKey:@"tap" key:@"esc"]; });
    add(@"制表键", canControl, ^{ [[LanDeskSession sharedSession] sendKey:@"tap" key:@"tab"]; });
    add(@"回车", canControl, ^{ [[LanDeskSession sharedSession] sendKey:@"tap" key:@"enter"]; });
    add(@"退格", canControl, ^{ [[LanDeskSession sharedSession] sendKey:@"tap" key:@"backspace"]; });
    add(@"右键单击", canControl, ^{
        RemoteView *view = weakSelf.remoteView;
        [[LanDeskSession sharedSession] sendMouseButton:@"click" button:@"right" x:view.cursorX y:view.cursorY];
    });
    add(@"画面缩放", YES, ^{
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.35 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
            [weakSelf showZoomMenu];
        });
    });
    add([NSString stringWithFormat:@"屏幕旋转（当前：%@）", [self rotationModeLabel]], YES, ^{
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.35 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
            [weakSelf showRotationMenu];
        });
    });
    add([NSString stringWithFormat:@"游戏模式：%@", self.gameMode ? @"开" : @"关"], YES, ^{
        [weakSelf toggleGameMode];
    });
    add(@"发送文件到电脑", canControl, ^{ [weakSelf pickFiles]; });
    add(@"手动发送本机剪贴板", canControl, ^{
        NSString *text = [UIPasteboard generalPasteboard].string;
        if (text.length == 0) {
            [weakSelf showHint:@"本机剪贴板为空"];
        } else {
            [[LanDeskSession sharedSession] sendClipboard:text];
            [weakSelf showHint:@"已发送剪贴板到电脑"];
        }
    });
    [sheet addAction:[UIAlertAction actionWithTitle:@"断开连接" style:UIAlertActionStyleDestructive handler:^(UIAlertAction *action) {
        [weakSelf disconnectAndFinish];
    }]];
    [sheet addAction:[UIAlertAction actionWithTitle:@"取消" style:UIAlertActionStyleCancel handler:nil]];
    if (sheet.popoverPresentationController != nil) {
        sheet.popoverPresentationController.sourceView = self.toolsButton;
        sheet.popoverPresentationController.sourceRect = self.toolsButton.bounds;
    }
    [self presentViewController:sheet animated:YES completion:nil];
}

- (void)showFpsMenu {
    UIAlertController *sheet = [UIAlertController alertControllerWithTitle:[NSString stringWithFormat:@"刷新率（当前 %ld FPS）", (long)self.currentFps]
                                                                   message:@"由控制端选择，默认 120 FPS；带宽不足时自动降低码率并跳帧"
                                                            preferredStyle:UIAlertControllerStyleActionSheet];
    __weak typeof(self) weakSelf = self;
    for (NSNumber *number in [LanDeskSession fpsOptions]) {
        NSInteger fps = number.integerValue;
        NSString *title = [NSString stringWithFormat:@"%ld FPS%@", (long)fps, fps == self.currentFps ? @" ✓" : @""];
        [sheet addAction:[UIAlertAction actionWithTitle:title style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
            typeof(self) strongSelf = weakSelf;
            if (strongSelf == nil) {
                return;
            }
            if ([[LanDeskSession sharedSession] setFps:fps]) {
                strongSelf.currentFps = fps;
                [[NSUserDefaults standardUserDefaults] setInteger:fps forKey:@"last_fps"];
                [[NSUserDefaults standardUserDefaults] synchronize];
                [strongSelf showHint:[NSString stringWithFormat:@"已请求 %ld FPS", (long)fps]];
            } else {
                [strongSelf showHint:@"无法设置刷新率"];
            }
        }]];
    }
    [sheet addAction:[UIAlertAction actionWithTitle:@"取消" style:UIAlertActionStyleCancel handler:nil]];
    if (sheet.popoverPresentationController != nil) {
        sheet.popoverPresentationController.sourceView = self.toolsButton;
        sheet.popoverPresentationController.sourceRect = self.toolsButton.bounds;
    }
    [self presentViewController:sheet animated:YES completion:nil];
}

- (void)showPcKeyboard {
    if (![self.mode isEqualToString:@"control"]) {
        [self showHint:@"当前为仅观看模式，无法操作电脑"];
        return;
    }
    [self dismissKeyboardInput];
    LDKeyboardPanelController *panel = [[LDKeyboardPanelController alloc] init];
    panel.modalPresentationStyle = UIModalPresentationOverFullScreen;
    panel.modalTransitionStyle = UIModalTransitionStyleCoverVertical;
    __weak typeof(self) weakSelf = self;
    panel.onPhoneKeyboard = ^{
        typeof(self) strongSelf = weakSelf;
        if (strongSelf != nil) {
            [strongSelf showKeyboardInput];
        }
    };
    [self presentViewController:panel animated:YES completion:nil];
}

- (void)showRotationMenu {
    NSInteger mode = [self rotationMode];
    UIAlertController *sheet = [UIAlertController alertControllerWithTitle:[NSString stringWithFormat:@"屏幕旋转（当前：%@）", [self rotationModeLabel]]
                                                                   message:@"跟随系统旋转会随手机自动旋转；也可以锁定横屏或竖屏。"
                                                            preferredStyle:UIAlertControllerStyleActionSheet];
    NSArray<NSString *> *titles = @[@"跟随系统旋转", @"锁定横屏", @"锁定竖屏"];
    __weak typeof(self) weakSelf = self;
    for (NSInteger i = 0; i < (NSInteger)titles.count; i++) {
        NSString *title = [NSString stringWithFormat:@"%@%@", titles[(NSUInteger)i], i == mode ? @" ✓" : @""];
        [sheet addAction:[UIAlertAction actionWithTitle:title style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
            typeof(self) strongSelf = weakSelf;
            if (strongSelf == nil) {
                return;
            }
            [[NSUserDefaults standardUserDefaults] setInteger:i forKey:@"viewer_rotation_mode"];
            [[NSUserDefaults standardUserDefaults] synchronize];
            [strongSelf applyRotationMode];
            [strongSelf showHint:[NSString stringWithFormat:@"屏幕旋转：%@", titles[(NSUInteger)i]]];
        }]];
    }
    [sheet addAction:[UIAlertAction actionWithTitle:@"取消" style:UIAlertActionStyleCancel handler:nil]];
    if (sheet.popoverPresentationController != nil) {
        sheet.popoverPresentationController.sourceView = self.toolsButton;
        sheet.popoverPresentationController.sourceRect = self.toolsButton.bounds;
    }
    [self presentViewController:sheet animated:YES completion:nil];
}

- (void)showZoomMenu {
    NSInteger percent = (NSInteger)(self.remoteView.zoom * 100.0 + 0.5);
    UIAlertController *sheet = [UIAlertController alertControllerWithTitle:[NSString stringWithFormat:@"画面缩放 · 当前 %ld%%", (long)percent]
                                                                   message:@"也可以直接在画面上双指捏合缩放"
                                                            preferredStyle:UIAlertControllerStyleActionSheet];
    __weak typeof(self) weakSelf = self;
    [sheet addAction:[UIAlertAction actionWithTitle:@"放大 (+25%)" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
        [weakSelf.remoteView zoomIn];
        [weakSelf showHint:[NSString stringWithFormat:@"画面缩放 %ld%%", (long)(weakSelf.remoteView.zoom * 100.0 + 0.5)]];
    }]];
    [sheet addAction:[UIAlertAction actionWithTitle:@"缩小 (-25%)" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
        [weakSelf.remoteView zoomOut];
        [weakSelf showHint:[NSString stringWithFormat:@"画面缩放 %ld%%", (long)(weakSelf.remoteView.zoom * 100.0 + 0.5)]];
    }]];
    [sheet addAction:[UIAlertAction actionWithTitle:@"还原 100%" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
        [weakSelf.remoteView resetZoom];
        [weakSelf showHint:@"画面缩放 100%"];
    }]];
    [sheet addAction:[UIAlertAction actionWithTitle:@"取消" style:UIAlertActionStyleCancel handler:nil]];
    if (sheet.popoverPresentationController != nil) {
        sheet.popoverPresentationController.sourceView = self.zoomButton;
        sheet.popoverPresentationController.sourceRect = self.zoomButton.bounds;
    }
    [self presentViewController:sheet animated:YES completion:nil];
}

- (void)pickFiles {
    if (![self.mode isEqualToString:@"control"]) {
        [self showHint:@"当前为仅观看模式，无法发送文件"];
        return;
    }
    UIDocumentPickerViewController *picker = [[UIDocumentPickerViewController alloc] initForOpeningContentTypes:@[UTTypeItem] asCopy:YES];
    picker.allowsMultipleSelection = YES;
    picker.delegate = self;
    [self presentViewController:picker animated:YES completion:nil];
}

#pragma mark - UIDocumentPickerDelegate

- (void)documentPicker:(UIDocumentPickerViewController *)controller didPickDocumentsAtURLs:(NSArray<NSURL *> *)urls {
    if (urls.count == 0) {
        return;
    }
    [[LanDeskSession sharedSession] sendFiles:urls];
    [self showHint:[NSString stringWithFormat:@"正在发送 %lu 个文件到电脑…", (unsigned long)urls.count] duration:10.0];
}

- (void)documentPickerWasCancelled:(UIDocumentPickerViewController *)controller {
}

#pragma mark - RemoteViewDelegate

- (void)remoteView:(RemoteView *)view didTapAtX:(CGFloat)x y:(CGFloat)y {
    [self dismissKeyboardInput];
    if (![self.mode isEqualToString:@"control"]) {
        return;
    }
    if (view.cursorRelative) {
        [[LanDeskSession sharedSession] sendMouseButtonRelative:@"click" button:@"left"];
        return;
    }
    view.cursorX = x;
    view.cursorY = y;
    [[LanDeskSession sharedSession] sendMouseButton:@"click" button:@"left" x:x y:y];
}

- (void)remoteView:(RemoteView *)view didBeginDragAtX:(CGFloat)x y:(CGFloat)y {
    [self dismissKeyboardInput];
    if (![self.mode isEqualToString:@"control"]) {
        return;
    }
    if (view.cursorRelative) {
        [[LanDeskSession sharedSession] sendMouseButtonRelative:@"down" button:@"left"];
        return;
    }
    view.cursorX = x;
    view.cursorY = y;
    [[LanDeskSession sharedSession] sendMouseButton:@"down" button:@"left" x:x y:y];
}

- (void)remoteView:(RemoteView *)view didMoveDragToX:(CGFloat)x y:(CGFloat)y {
    if (![self.mode isEqualToString:@"control"]) {
        return;
    }
    view.cursorX = x;
    view.cursorY = y;
    [[LanDeskSession sharedSession] sendMouseMove:x ny:y];
}

- (void)remoteView:(RemoteView *)view didMoveRelativeX:(CGFloat)dx y:(CGFloat)dy {
    if (![self.mode isEqualToString:@"control"]) {
        return;
    }
    [[LanDeskSession sharedSession] sendMouseMoveRelativeX:dx y:dy];
}

- (void)remoteView:(RemoteView *)view didEndDragAtX:(CGFloat)x y:(CGFloat)y {
    if (![self.mode isEqualToString:@"control"]) {
        return;
    }
    if (view.cursorRelative) {
        [[LanDeskSession sharedSession] sendMouseButtonRelative:@"up" button:@"left"];
        return;
    }
    view.cursorX = x;
    view.cursorY = y;
    [[LanDeskSession sharedSession] sendMouseButton:@"up" button:@"left" x:x y:y];
}

- (void)remoteView:(RemoteView *)view didRightClickAtX:(CGFloat)x y:(CGFloat)y {
    [self dismissKeyboardInput];
    if (![self.mode isEqualToString:@"control"]) {
        return;
    }
    if (view.cursorRelative) {
        [[LanDeskSession sharedSession] sendMouseButtonRelative:@"click" button:@"right"];
        return;
    }
    view.cursorX = x;
    view.cursorY = y;
    [[LanDeskSession sharedSession] sendMouseButton:@"click" button:@"right" x:x y:y];
}

- (void)remoteView:(RemoteView *)view didRightMouseDownAtX:(CGFloat)x y:(CGFloat)y {
    [self dismissKeyboardInput];
    if (![self.mode isEqualToString:@"control"]) {
        return;
    }
    if (view.cursorRelative) {
        [[LanDeskSession sharedSession] sendMouseButtonRelative:@"down" button:@"right"];
        return;
    }
    view.cursorX = x;
    view.cursorY = y;
    [[LanDeskSession sharedSession] sendMouseButton:@"down" button:@"right" x:x y:y];
}

- (void)remoteView:(RemoteView *)view didRightMouseUpAtX:(CGFloat)x y:(CGFloat)y {
    if (![self.mode isEqualToString:@"control"]) {
        return;
    }
    if (view.cursorRelative) {
        [[LanDeskSession sharedSession] sendMouseButtonRelative:@"up" button:@"right"];
        return;
    }
    view.cursorX = x;
    view.cursorY = y;
    [[LanDeskSession sharedSession] sendMouseButton:@"up" button:@"right" x:x y:y];
}

- (void)remoteView:(RemoteView *)view didScrollWheel:(NSInteger)delta {
    if (![self.mode isEqualToString:@"control"]) {
        return;
    }
    [[LanDeskSession sharedSession] sendWheel:delta];
}

- (void)remoteViewDidAttemptBlockedAction:(RemoteView *)view {
    [self showHint:@"当前为仅观看模式，无法操作电脑"];
}

#pragma mark - LDSessionDelegate

- (void)session:(LanDeskSession *)session didUpdateCursorVisible:(BOOL)visible relative:(BOOL)relative {
    self.remoteView.cursorVisible = visible;
    self.remoteView.cursorRelative = relative;
}

- (void)session:(LanDeskSession *)session didChangeGameMode:(BOOL)enabled gamepadAvailable:(BOOL)gamepadAvailable {
    self.gameMode = enabled;
    self.gamepadAvailable = gamepadAvailable;
    if (enabled) {
        [self showHint:@"游戏模式已开启：低延迟 + 全画质 + 手柄输入"];
        [self sendGamepadState];
    } else {
        [self showHint:@"游戏模式已关闭"];
    }
}

- (void)session:(LanDeskSession *)session didUpdateLatency:(CGFloat)latencyMs {
    self.latencyMs = latencyMs;
    [self updateNetStatus];
}

- (void)session:(LanDeskSession *)session didUpdateNetworkStats:(CGFloat)fps kbps:(CGFloat)kbps dropped:(NSInteger)dropped targetFps:(NSInteger)targetFps quality:(NSString *)quality {
    self.netFps = fps;
    self.netKbps = kbps;
    self.netDropped = dropped;
    if (targetFps > 0) {
        self.netTargetFps = targetFps;
    }
    if (quality.length > 0) {
        self.netQuality = quality;
    }
    [self updateNetStatus];
}

- (void)session:(LanDeskSession *)session didChangeState:(LDSessionState)state message:(NSString *)message {
    if (state == LDSessionStateDisconnected || state == LDSessionStateError) {
        if (!self.finishing) {
            self.finishing = YES;
            [self showDisconnectedDialog:message];
        }
    }
}

- (void)session:(LanDeskSession *)session didAuthenticate:(LDHelloInfo *)info {
    if (info != nil) {
        [self applyInfo:info];
    }
}

- (void)session:(LanDeskSession *)session didReceiveFrame:(UIImage *)image seq:(uint32_t)seq {
    self.videoLayer.hidden = YES;
    [self.remoteView setFrameImage:image];
}

- (void)session:(LanDeskSession *)session didReceiveVideoSampleBuffer:(CMSampleBufferRef)sampleBuffer {
    self.videoLayer.hidden = NO;
    if (self.videoLayer.status == AVQueuedSampleBufferRenderingStatusFailed || self.videoLayer.requiresFlushToResumeDecoding) {
        [self.videoLayer flush];
    }
    [self.videoLayer enqueueSampleBuffer:sampleBuffer];
}

- (void)session:(LanDeskSession *)session didChangeVideoSize:(CGSize)size {
    if (size.width > 0 && size.height > 0) {
        self.videoLayer.hidden = NO;
        [self.remoteView setVideoActive:YES size:size];
    } else {
        self.videoLayer.hidden = YES;
        [self.videoLayer flush];
        [self.remoteView setVideoActive:NO size:CGSizeZero];
    }
}

- (void)session:(LanDeskSession *)session didUpdateStats:(CGFloat)fps kbps:(CGFloat)kbps {
    self.statsLabel.text = [NSString stringWithFormat:@"%.0f FPS · %.0f KB/s", fps, kbps];
}

- (void)session:(LanDeskSession *)session didReceiveClipboard:(NSString *)text {
    [self applyRemoteClipboard:text];
}

- (void)session:(LanDeskSession *)session didReceiveToast:(NSString *)text {
    [self showHint:text];
}

- (void)session:(LanDeskSession *)session didChangeMode:(NSString *)mode reason:(NSString *)reason {
    self.mode = [mode isEqualToString:@"control"] ? @"control" : @"view";
    self.remoteView.controlEnabled = [self.mode isEqualToString:@"control"];
    [self updateModeBadge];
    if ([self.mode isEqualToString:@"view"]) {
        [self dismissKeyboardInput];
        [self showHint:[NSString stringWithFormat:@"已切换为仅观看：%@", reason.length > 0 ? reason : @"被控端限制"] duration:5.0];
    } else {
        [self showHint:@"已切换为控制模式"];
    }
}

- (void)session:(LanDeskSession *)session fileStarted:(NSString *)name size:(int64_t)size index:(NSInteger)index total:(NSInteger)total {
    [self showHint:[NSString stringWithFormat:@"正在发送 %ld/%ld：%@", (long)index, (long)total, name] duration:60.0];
}

- (void)session:(LanDeskSession *)session fileProgress:(NSString *)name sent:(int64_t)sent total:(int64_t)total index:(NSInteger)index totalFiles:(NSInteger)totalFiles {
    NSInteger percent = total > 0 ? (NSInteger)MIN((int64_t)100, sent * 100 / total) : 0;
    [self showHint:[NSString stringWithFormat:@"正在发送 %ld/%ld：%@ · %ld%%", (long)index, (long)totalFiles, name, (long)percent] duration:60.0];
}

- (void)session:(LanDeskSession *)session fileDone:(NSString *)name index:(NSInteger)index total:(NSInteger)total {
    [self showHint:[NSString stringWithFormat:@"已发送 %ld/%ld：%@", (long)index, (long)total, name] duration:3.0];
}

- (void)session:(LanDeskSession *)session fileError:(NSString *)name message:(NSString *)message {
    NSString *text = name.length > 0 ? [NSString stringWithFormat:@"文件发送失败：%@", name] : @"文件发送失败";
    if (message.length > 0) {
        text = [text stringByAppendingFormat:@" · %@", message];
    }
    [self showHint:text duration:5.0];
}

- (void)session:(LanDeskSession *)session fileBatchDone:(NSInteger)count totalSize:(int64_t)totalSize {
    if (count > 0) {
        [self showHint:[NSString stringWithFormat:@"已发送 %ld 个文件到电脑（%@）", (long)count, ldFormatSize(totalSize)] duration:4.0];
    }
}

@end
