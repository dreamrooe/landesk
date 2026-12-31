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
    panel.backgroundColor = ldColor(0x1C1C1E);
    panel.layer.cornerRadius = 18.0;
    panel.layer.masksToBounds = YES;
    panel.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:panel];

    UIView *topBar = [[UIView alloc] init];
    topBar.backgroundColor = ldColor(0x0B0B0C);
    topBar.translatesAutoresizingMaskIntoConstraints = NO;
    [panel addSubview:topBar];

    UILabel *title = [[UILabel alloc] init];
    title.text = @"电脑键盘";
    title.textColor = ldColor(0xFFFFFF);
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
    [close setTitleColor:ldColor(0xFFFFFF) forState:UIControlStateNormal];
    close.titleLabel.font = [UIFont systemFontOfSize:13 weight:UIFontWeightSemibold];
    close.backgroundColor = ldColor(0x2C2C2E);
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
    _statusLabel.textColor = ldColor(0x4DA3FF);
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
        [button setTitleColor:ldColor(0xFFFFFF) forState:UIControlStateNormal];
        button.titleLabel.font = [UIFont systemFontOfSize:(modifier ? 13.0 : 11.0) weight:UIFontWeightSemibold];
        button.titleLabel.adjustsFontSizeToFitWidth = YES;
        button.titleLabel.minimumScaleFactor = 0.55;
        button.backgroundColor = ldColor(0x2C2C2E);
        button.layer.cornerRadius = 6.0;
        button.layer.borderWidth = 1.0;
        button.layer.borderColor = ldColor(0x3A3A3C).CGColor;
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
        button.backgroundColor = active ? ldColor(0x0A84FF) : ldColor(0x2C2C2E);
        [button setTitleColor:ldColor(0xFFFFFF) forState:UIControlStateNormal];
        button.layer.borderColor = (active ? ldColor(0x409CFF) : ldColor(0x3A3A3C)).CGColor;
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


@interface LDSheetButton : UIButton
@property(nonatomic, copy, nullable) void (^onTap)(void);
@end

@implementation LDSheetButton
- (instancetype)initWithFrame:(CGRect)frame {
    self = [super initWithFrame:frame];
    if (self) {
        [self addTarget:self action:@selector(ldSheetTapped) forControlEvents:UIControlEventTouchUpInside];
    }
    return self;
}
- (void)ldSheetTapped {
    if (self.onTap != nil) {
        self.onTap();
    }
}
@end

@interface LDSheetRow : UIView
@property(nonatomic, copy, nullable) void (^onTap)(void);
@end

@implementation LDSheetRow
- (void)touchesEnded:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    [super touchesEnded:touches withEvent:event];
    if (self.onTap != nil) {
        self.onTap();
    }
}
@end

@interface LDSheetSegmented : UISegmentedControl
@property(nonatomic, copy, nullable) void (^onChange)(NSInteger index);
@end

@implementation LDSheetSegmented
- (instancetype)initWithItems:(NSArray *)items {
    self = [super initWithItems:items];
    if (self) {
        self.backgroundColor = ldColor(0x2C2C2E);
        self.selectedSegmentTintColor = ldColor(0x0A84FF);
        [self setTitleTextAttributes:@{NSForegroundColorAttributeName: ldColor(0xB3B3B8), NSFontAttributeName: [UIFont systemFontOfSize:12 weight:UIFontWeightSemibold]} forState:UIControlStateNormal];
        [self setTitleTextAttributes:@{NSForegroundColorAttributeName: ldColor(0xFFFFFF), NSFontAttributeName: [UIFont systemFontOfSize:12 weight:UIFontWeightSemibold]} forState:UIControlStateSelected];
        [self addTarget:self action:@selector(ldSheetChanged) forControlEvents:UIControlEventValueChanged];
    }
    return self;
}
- (void)ldSheetChanged {
    if (self.onChange != nil) {
        self.onChange(self.selectedSegmentIndex);
    }
}
@end

@interface LDSheetSwitch : UISwitch
@property(nonatomic, copy, nullable) void (^onChange)(BOOL on);
@end

@implementation LDSheetSwitch
- (instancetype)initWithFrame:(CGRect)frame {
    self = [super initWithFrame:frame];
    if (self) {
        self.onTintColor = ldColor(0x0A84FF);
        [self addTarget:self action:@selector(ldSheetChanged) forControlEvents:UIControlEventValueChanged];
    }
    return self;
}
- (void)ldSheetChanged {
    if (self.onChange != nil) {
        self.onChange(self.isOn);
    }
}
@end

@interface ViewerViewController () <LDSessionDelegate, RemoteViewDelegate, UIDocumentPickerDelegate, UITextFieldDelegate>
@property(nonatomic, strong) RemoteView *remoteView;
@property(nonatomic, strong, nullable) UIImage *pendingDisplayImage;
@property(nonatomic, assign) BOOL displayFrameScheduled;
@property(nonatomic, strong) AVSampleBufferDisplayLayer *videoLayer;
@property(nonatomic, strong) UIView *topBar;
@property(nonatomic, strong) UILabel *hostTitleLabel;
@property(nonatomic, strong) UILabel *modeBadgeLabel;
@property(nonatomic, strong) UILabel *statsLabel;
@property(nonatomic, strong) UILabel *videoDebugLabel;
@property(nonatomic, assign) CFAbsoluteTime lastVideoDebugLogTime;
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
@property(nonatomic, strong, nullable) UIButton *bottomBarHandle;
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
@property(nonatomic, strong, nullable) NSTimer *videoWatchdogTimer;
@property(nonatomic, assign) CFAbsoluteTime lastVideoFrameTime;
@property(nonatomic, assign) BOOL videoFallbackRequested;
@property(nonatomic, assign) BOOL videoErrorShown;
@property(nonatomic, strong, nullable) UIView *toolsOverlay;
@property(nonatomic, strong, nullable) UIView *toolsSheet;
@property(nonatomic, strong, nullable) UILabel *toolsTitleLabel;
@property(nonatomic, strong, nullable) UIButton *toolsBackButton;
@property(nonatomic, strong, nullable) UIStackView *toolsContentStack;
@property(nonatomic, copy) NSString *toolsPage;
@property(nonatomic, assign) BOOL pointerMode;
@property(nonatomic, assign) BOOL mouseButtonsVisible;
@property(nonatomic, assign) BOOL clipboardSyncEnabled;
@property(nonatomic, copy) NSString *currentQuality;
@property(nonatomic, copy) NSString *currentResolution;
@property(nonatomic, copy) NSString *currentCodec;
@property(nonatomic, copy) NSString *currentColorMode;
@property(nonatomic, assign) NSInteger currentMonitor;
@property(nonatomic, assign) NSInteger monitorCount;
@property(nonatomic, assign) BOOL hardwareEncoding;
@property(nonatomic, strong, nullable) UIView *mouseButtonsBar;
@end

@implementation ViewerViewController

- (void)dealloc {
    [[NSNotificationCenter defaultCenter] removeObserver:self];
    [_hintTimer invalidate];
    [_pingTimer invalidate];
    [_netHideTimer invalidate];
    [_videoWatchdogTimer invalidate];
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
    self.toolsPage = @"root";
    self.pointerMode = YES;
    self.mouseButtonsVisible = NO;
    self.clipboardSyncEnabled = YES;
    self.currentQuality = @"high";
    self.currentResolution = @"native";
    self.currentCodec = @"h264";
    self.currentColorMode = @"420";
    self.currentMonitor = 0;
    self.monitorCount = 1;
    self.hardwareEncoding = YES;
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
    if ([[NSUserDefaults standardUserDefaults] boolForKey:@"pending_open_files"]) {
        [[NSUserDefaults standardUserDefaults] setBool:NO forKey:@"pending_open_files"];
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.8 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
            [self pickFiles];
        });
    }
    if (self.pingTimer == nil) {
        self.pingTimer = [NSTimer scheduledTimerWithTimeInterval:1.0 target:self selector:@selector(sendPing) userInfo:nil repeats:YES];
    }
    if (self.videoWatchdogTimer == nil) {
        self.videoWatchdogTimer = [NSTimer scheduledTimerWithTimeInterval:0.5 target:self selector:@selector(videoWatchdogTick) userInfo:nil repeats:YES];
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
    self.remoteView.frame = self.view.bounds;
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
    CGFloat longSide = MAX(self.view.bounds.size.width, self.view.bounds.size.height);
    CGFloat scale = UIScreen.mainScreen.scale;
    NSInteger maxPixel = (NSInteger)MAX(720.0, longSide * scale);
    [LanDeskSession sharedSession].decodeMaxPixelSize = maxPixel;
    if (self.bottomBarHandle != nil && !self.bottomBarHandle.hidden) {
        [self clampBottomBarHandle];
    }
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
    if (mode == 1) {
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
    [button setTitleColor:ldColor(0xFFFFFF) forState:UIControlStateNormal];
    button.titleLabel.font = [UIFont systemFontOfSize:13 weight:UIFontWeightSemibold];
    button.backgroundColor = ldColor(0x2C2C2E);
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
    [self.view.layer insertSublayer:self.videoLayer below:self.remoteView.layer];

    self.topBar = [[UIView alloc] init];
    self.topBar.backgroundColor = [UIColor colorWithWhite:0.04 alpha:0.94];
    self.topBar.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:self.topBar];
    [NSLayoutConstraint activateConstraints:@[
        [self.topBar.topAnchor constraintEqualToAnchor:self.view.topAnchor],
        [self.topBar.leadingAnchor constraintEqualToAnchor:self.view.leadingAnchor],
        [self.topBar.trailingAnchor constraintEqualToAnchor:self.view.trailingAnchor],
    ]];

    self.videoDebugLabel = [[UILabel alloc] init];
    self.videoDebugLabel.translatesAutoresizingMaskIntoConstraints = NO;
    self.videoDebugLabel.numberOfLines = 2;
    self.videoDebugLabel.font = [UIFont monospacedSystemFontOfSize:10 weight:UIFontWeightRegular];
    self.videoDebugLabel.textColor = [UIColor colorWithWhite:1.0 alpha:0.92];
    self.videoDebugLabel.backgroundColor = [UIColor colorWithWhite:0.0 alpha:0.48];
    self.videoDebugLabel.layer.cornerRadius = 4.0;
    self.videoDebugLabel.layer.masksToBounds = YES;
    self.videoDebugLabel.userInteractionEnabled = NO;
    self.videoDebugLabel.text = @"连接: 等待连接 · 编码: h264 · 硬解: 等待";
    [self.view addSubview:self.videoDebugLabel];
    [NSLayoutConstraint activateConstraints:@[
        [self.videoDebugLabel.topAnchor constraintEqualToAnchor:self.topBar.bottomAnchor constant:4.0],
        [self.videoDebugLabel.leadingAnchor constraintEqualToAnchor:self.view.leadingAnchor constant:6.0],
        [self.videoDebugLabel.trailingAnchor constraintLessThanOrEqualToAnchor:self.view.trailingAnchor constant:-6.0],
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
    self.hostTitleLabel.textColor = ldColor(0xFFFFFF);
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
    self.expandButton.backgroundColor = [UIColor colorWithWhite:0.12 alpha:0.94];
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
    self.statsLabel.textColor = ldColor(0xB3B3B8);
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
    self.hintContainer.backgroundColor = [UIColor colorWithWhite:0.08 alpha:0.94];
    self.hintContainer.layer.cornerRadius = 12.0;
    self.hintContainer.translatesAutoresizingMaskIntoConstraints = NO;
    self.hintContainer.hidden = YES;
    self.hintContainer.userInteractionEnabled = NO;
    [self.view addSubview:self.hintContainer];
    self.hintLabel = [[UILabel alloc] init];
    self.hintLabel.textColor = ldColor(0xFFFFFF);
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
    [self buildMouseButtonsBar];
    self.remoteView.pointerMode = self.pointerMode;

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
    [button setTitleColor:ldColor(0xFFFFFF) forState:UIControlStateNormal];
    button.titleLabel.font = [UIFont systemFontOfSize:13 weight:UIFontWeightSemibold];
    button.backgroundColor = primary ? ldColor(0x0A84FF) : ldColor(0x2C2C2E);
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
    [button setTitleColor:ldColor(0xFFFFFF) forState:UIControlStateNormal];
    button.titleLabel.font = [UIFont systemFontOfSize:12 weight:UIFontWeightSemibold];
    button.titleLabel.adjustsFontSizeToFitWidth = YES;
    button.titleLabel.minimumScaleFactor = 0.6;
    button.backgroundColor = ldColor(0x2C2C2E);
    button.layer.cornerRadius = 7.0;
    button.layer.borderWidth = 1.0;
    button.layer.borderColor = ldColor(0x3A3A3C).CGColor;
    button.translatesAutoresizingMaskIntoConstraints = NO;
    [button.heightAnchor constraintEqualToConstant:34.0].active = YES;
    [button.widthAnchor constraintGreaterThanOrEqualToConstant:46.0].active = YES;
    [button addTarget:self action:@selector(shortcutTapped:) forControlEvents:UIControlEventTouchUpInside];
    return button;
}

- (void)buildKeyboardBar {
    self.keyboardBar = [[UIView alloc] init];
    self.keyboardBar.backgroundColor = [UIColor colorWithWhite:0.08 alpha:0.98];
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
    [self updateMouseButtonsVisibility];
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
    [self.videoWatchdogTimer invalidate];
    self.videoWatchdogTimer = nil;
}

- (void)applyInfo:(LDHelloInfo *)info {
    self.mode = [info.mode isEqualToString:@"control"] ? @"control" : @"view";
    self.currentFps = [LanDeskSession normalizeFps:info.fps];
    self.hostTitleLabel.text = info.hostName.length > 0 ? info.hostName : @"电脑";
    self.remoteView.controlEnabled = [self.mode isEqualToString:@"control"];
    if ([info.codec isEqualToString:@"h264"] && info.frameW > 0 && info.frameH > 0) {
        self.videoLayer.hidden = NO;
        if (self.lastVideoFrameTime <= 0.0) {
            self.lastVideoFrameTime = CFAbsoluteTimeGetCurrent();
        }
        [self.remoteView setVideoActive:YES size:CGSizeMake(info.frameW, info.frameH)];
    } else if (![info.codec isEqualToString:@"h264"]) {
        self.videoLayer.hidden = YES;
        self.lastVideoFrameTime = CFAbsoluteTimeGetCurrent();
        self.videoFallbackRequested = NO;
        self.videoErrorShown = NO;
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
        self.currentQuality = info.quality;
    }
    if (info.resolution.length > 0) self.currentResolution = info.resolution;
    if (info.colorMode.length > 0) self.currentColorMode = info.colorMode;
    if (info.codec.length > 0) self.currentCodec = info.codec;
    self.hardwareEncoding = info.hardware;
    self.currentMonitor = info.monitor;
    self.monitorCount = MAX(1, info.monitorCount);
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
    if (self.finishing || !self.clipboardSyncEnabled) {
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
    self.bottomBar.backgroundColor = [UIColor colorWithWhite:0.03 alpha:0.82];
    self.bottomBar.layer.cornerRadius = 16.0;
    self.bottomBar.layer.masksToBounds = YES;
    self.bottomBar.layer.borderWidth = 0.5;
    self.bottomBar.layer.borderColor = ldColor(0x3A3A3C).CGColor;
    self.bottomBar.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:self.bottomBar];
    UIStackView *stack = [[UIStackView alloc] init];
    stack.axis = UILayoutConstraintAxisVertical;
    stack.distribution = UIStackViewDistributionFillEqually;
    stack.alignment = UIStackViewAlignmentFill;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    [self.bottomBar addSubview:stack];
    UIButton *collapse = [UIButton buttonWithType:UIButtonTypeCustom];
    [collapse setTitle:@"▶" forState:UIControlStateNormal];
    [collapse setTitleColor:ldColor(0xFFFFFF) forState:UIControlStateNormal];
    collapse.titleLabel.font = [UIFont systemFontOfSize:15 weight:UIFontWeightBold];
    collapse.backgroundColor = [UIColor clearColor];
    collapse.accessibilityLabel = @"收起侧边栏";
    [collapse addTarget:self action:@selector(collapseBottomBar) forControlEvents:UIControlEventTouchUpInside];
    [stack addArrangedSubview:collapse];
    [stack addArrangedSubview:[self bottomBarItemWithTitle:@"操作" image:@"slider.horizontal.3" action:@selector(bottomToolsTapped)]];
    [stack addArrangedSubview:[self bottomBarItemWithTitle:@"键盘" image:@"keyboard" action:@selector(bottomKeyboardTapped)]];
    [stack addArrangedSubview:[self bottomBarItemWithTitle:@"显示桌面" image:@"desktopcomputer" action:@selector(bottomShowDesktopTapped)]];
    [stack addArrangedSubview:[self bottomBarItemWithTitle:@"展开所有窗口" image:@"square.grid.2x2" action:@selector(bottomTaskViewTapped)]];
    [NSLayoutConstraint activateConstraints:@[
        [self.bottomBar.trailingAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.trailingAnchor constant:-8.0],
        [self.bottomBar.centerYAnchor constraintEqualToAnchor:self.view.centerYAnchor],
        [self.bottomBar.widthAnchor constraintEqualToConstant:64.0],
        [self.bottomBar.heightAnchor constraintEqualToConstant:250.0],
        [stack.topAnchor constraintEqualToAnchor:self.bottomBar.topAnchor constant:4.0],
        [stack.leadingAnchor constraintEqualToAnchor:self.bottomBar.leadingAnchor],
        [stack.trailingAnchor constraintEqualToAnchor:self.bottomBar.trailingAnchor],
        [stack.bottomAnchor constraintEqualToAnchor:self.bottomBar.bottomAnchor constant:-4.0],
    ]];
    self.bottomBarHandle = [UIButton buttonWithType:UIButtonTypeCustom];
    self.bottomBarHandle.frame = CGRectMake(0, 0, 44.0, 44.0);
    [self.bottomBarHandle setTitle:@"◀" forState:UIControlStateNormal];
    [self.bottomBarHandle setTitleColor:ldColor(0xFFFFFF) forState:UIControlStateNormal];
    self.bottomBarHandle.titleLabel.font = [UIFont systemFontOfSize:16 weight:UIFontWeightBold];
    self.bottomBarHandle.backgroundColor = [UIColor colorWithWhite:0.05 alpha:0.92];
    self.bottomBarHandle.layer.cornerRadius = 22.0;
    self.bottomBarHandle.layer.borderWidth = 0.5;
    self.bottomBarHandle.layer.borderColor = ldColor(0x3A3A3C).CGColor;
    self.bottomBarHandle.accessibilityLabel = @"展开侧边栏";
    self.bottomBarHandle.hidden = YES;
    [self.bottomBarHandle addTarget:self action:@selector(expandBottomBar) forControlEvents:UIControlEventTouchUpInside];
    UIPanGestureRecognizer *handlePan = [[UIPanGestureRecognizer alloc] initWithTarget:self action:@selector(bottomBarHandlePanned:)];
    [self.bottomBarHandle addGestureRecognizer:handlePan];
    [self.view addSubview:self.bottomBarHandle];
}

- (void)collapseBottomBar {
    if (self.bottomBar == nil || self.bottomBarHandle == nil) {
        return;
    }
    self.bottomBar.hidden = YES;
    self.bottomBarHandle.hidden = NO;
    [self.view bringSubviewToFront:self.bottomBarHandle];
    NSUserDefaults *defaults = [NSUserDefaults standardUserDefaults];
    CGFloat width = 44.0;
    CGFloat height = 44.0;
    CGFloat maxX = MAX(0.0, self.view.bounds.size.width - width - 4.0);
    CGFloat maxY = MAX(0.0, self.view.bounds.size.height - height - 4.0);
    if ([defaults objectForKey:@"viewer_tool_handle_x"] != nil) {
        self.bottomBarHandle.frame = CGRectMake(MIN(maxX, MAX(0.0, [defaults doubleForKey:@"viewer_tool_handle_x"])),
                                                MIN(maxY, MAX(0.0, [defaults doubleForKey:@"viewer_tool_handle_y"])),
                                                width, height);
    } else {
        self.bottomBarHandle.frame = CGRectMake(MAX(0.0, self.view.bounds.size.width - width - 8.0),
                                                MAX(0.0, (self.view.bounds.size.height - height) / 2.0),
                                                width, height);
    }
}

- (void)expandBottomBar {
    self.bottomBar.hidden = NO;
    self.bottomBarHandle.hidden = YES;
    [self.view bringSubviewToFront:self.bottomBar];
    [self updateMouseButtonsVisibility];
}

- (void)clampBottomBarHandle {
    if (self.bottomBarHandle == nil) {
        return;
    }
    CGRect frame = self.bottomBarHandle.frame;
    CGFloat maxX = MAX(0.0, self.view.bounds.size.width - frame.size.width - 4.0);
    CGFloat maxY = MAX(0.0, self.view.bounds.size.height - frame.size.height - 4.0);
    frame.origin.x = MIN(maxX, MAX(0.0, frame.origin.x));
    frame.origin.y = MIN(maxY, MAX(0.0, frame.origin.y));
    self.bottomBarHandle.frame = frame;
}

- (void)bottomBarHandlePanned:(UIPanGestureRecognizer *)pan {
    CGPoint translation = [pan translationInView:self.view];
    CGRect frame = self.bottomBarHandle.frame;
    frame.origin.x += translation.x;
    frame.origin.y += translation.y;
    self.bottomBarHandle.frame = frame;
    [pan setTranslation:CGPointZero inView:self.view];
    [self clampBottomBarHandle];
    if (pan.state == UIGestureRecognizerStateEnded || pan.state == UIGestureRecognizerStateCancelled) {
        NSUserDefaults *defaults = [NSUserDefaults standardUserDefaults];
        [defaults setDouble:self.bottomBarHandle.frame.origin.x forKey:@"viewer_tool_handle_x"];
        [defaults setDouble:self.bottomBarHandle.frame.origin.y forKey:@"viewer_tool_handle_y"];
        [defaults synchronize];
    }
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
    [self updateMouseButtonsVisibility];
    [self.keyboardField becomeFirstResponder];
    [self showHint:@"直接输入即可发送到电脑，点画面可收起键盘" duration:2.5];
}

- (void)dismissKeyboardInput {
    self.phoneKeyboardActive = NO;
    self.keyboardBar.hidden = YES;
    self.keyboardBarBottomConstraint.constant = 0.0;
    [self updateMouseButtonsVisibility];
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
    [self showControlSheet];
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
    self.currentCodec = @"jpeg";
    self.videoLayer.hidden = YES;
    self.lastVideoFrameTime = CFAbsoluteTimeGetCurrent();
    self.videoFallbackRequested = NO;
    self.videoErrorShown = NO;
    self.pendingDisplayImage = image;
    if (!self.displayFrameScheduled) {
        self.displayFrameScheduled = YES;
        __weak typeof(self) weakSelf = self;
        dispatch_async(dispatch_get_main_queue(), ^{
            ViewerViewController *strongSelf = weakSelf;
            if (strongSelf == nil) {
                return;
            }
            strongSelf.displayFrameScheduled = NO;
            UIImage *latest = strongSelf.pendingDisplayImage;
            strongSelf.pendingDisplayImage = nil;
            if (latest != nil) {
                [strongSelf.remoteView setFrameImage:latest];
            }
        });
    }
    if (seq == 1 || (seq % 120) == 0) {
        NSLog(@"[LanDesk] JPEG frame coalesced seq=%u size=%.0fx%.0f", seq, image.size.width, image.size.height);
    }
}

- (void)session:(LanDeskSession *)session didReceiveVideoSampleBuffer:(CMSampleBufferRef)sampleBuffer {
    self.currentCodec = @"h264";
    self.videoLayer.hidden = NO;
    self.lastVideoFrameTime = CFAbsoluteTimeGetCurrent();
    self.videoErrorShown = NO;
    if (self.videoLayer.status == AVQueuedSampleBufferRenderingStatusFailed || self.videoLayer.requiresFlushToResumeDecoding) {
        [self.videoLayer flush];
    }
    [self.videoLayer enqueueSampleBuffer:sampleBuffer];
    if (self.videoLayer.status == AVQueuedSampleBufferRenderingStatusFailed && !self.videoFallbackRequested) {
        self.videoFallbackRequested = YES;
        NSLog(@"[LanDesk] AVSampleBufferDisplayLayer failed; fallback to JPEG");
        [[LanDeskSession sharedSession] fallbackToJpeg];
        [self showHint:@"H.264 解码异常，已切换为图片模式" duration:4.0];
    }
}

- (void)videoWatchdogTick {
    CFAbsoluteTime now = CFAbsoluteTimeGetCurrent();
    [self updateVideoDebugLabel];
    if (![self.currentCodec isEqualToString:@"h264"] || self.videoLayer.hidden) {
        return;
    }
    if (self.lastVideoFrameTime <= 0.0) {
        self.lastVideoFrameTime = now;
        return;
    }
    if (!self.videoFallbackRequested && now - self.lastVideoFrameTime > 2.5) {
        self.videoFallbackRequested = YES;
        NSLog(@"[LanDesk] No H.264 frame rendered for 2.5s; fallback to JPEG");
        [[LanDeskSession sharedSession] fallbackToJpeg];
        [self showHint:@"H.264 画面无响应，已切换为图片模式" duration:4.0];
        [self updateVideoDebugLabel];
        return;
    }
    if (self.videoFallbackRequested && !self.videoErrorShown && now - self.lastVideoFrameTime > 4.0) {
        self.videoErrorShown = YES;
        NSLog(@"[LanDesk] No JPEG frame received after H.264 fallback");
        [self showHint:@"暂未收到电脑画面，请检查连接或切换画质" duration:4.0];
        [self updateVideoDebugLabel];
    }
}

- (void)updateVideoDebugLabel {
    LanDeskSession *session = [LanDeskSession sharedSession];
    NSString *state = @"空闲";
    switch (session.state) {
        case LDSessionStateConnecting: state = @"连接中"; break;
        case LDSessionStateAuthenticating: state = @"认证中"; break;
        case LDSessionStateConnected: state = @"已连接"; break;
        case LDSessionStateDisconnected: state = @"已断开"; break;
        case LDSessionStateError: state = @"错误"; break;
        default: state = @"空闲"; break;
    }
    CFAbsoluteTime now = CFAbsoluteTimeGetCurrent();
    double since = self.lastVideoFrameTime > 0.0 ? now - self.lastVideoFrameTime : 0.0;
    NSString *warning = @"";
    if (session.state == LDSessionStateConnected && since > 4.0) {
        warning = [NSString stringWithFormat:@"\n⚠ 已 %.1fs 未收到画面，请检查编码或网络", since];
    } else if (session.decodeFailureCount > 0 && session.decodedFrameCount == 0) {
        warning = @"\n⚠ 画面解码失败，正在尝试 JPEG 回退";
    }
    NSString *hardware = ([self.currentCodec isEqualToString:@"h264"] && session.hardwareDecodeActive)
        ? @"AVSampleBuffer"
        : @"关";
    self.videoDebugLabel.text = [NSString stringWithFormat:@"连接:%@ · 编码:%@ · 硬解:%@\n收帧:%lu · 解码:%lu/%lu · 丢帧:%lu · 缩放:%.1fx%@",
                                 state, self.currentCodec, hardware,
                                 (unsigned long)session.receivedFrameCount,
                                 (unsigned long)session.decodedFrameCount,
                                 (unsigned long)session.decodeFailureCount,
                                 (unsigned long)session.droppedFrameCount,
                                 self.remoteView.zoom,
                                 warning];
    if (now - self.lastVideoDebugLogTime > 3.0) {
        self.lastVideoDebugLogTime = now;
        NSLog(@"[LanDesk] video state=%@ codec=%@ recv=%lu decoded=%lu failed=%lu zoom=%.2f since_frame=%.1fs",
              state, self.currentCodec,
              (unsigned long)session.receivedFrameCount,
              (unsigned long)session.decodedFrameCount,
              (unsigned long)session.decodeFailureCount,
              self.remoteView.zoom, since);
    }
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

- (void)session:(LanDeskSession *)session didReceiveControlConflict:(NSString *)currentController handler:(void (^)(NSString *choice))handler {
    UIAlertController *alert = [UIAlertController alertControllerWithTitle:@"已有控制端在操作"
                                                                   message:[NSString stringWithFormat:@"当前已有控制端“%@”正在操作。\n\n选择“接管控制”会断开对方；选择“仅观看”则只查看画面。", currentController.length > 0 ? currentController : @"其他控制端"]
                                                            preferredStyle:UIAlertControllerStyleAlert];
    [alert addAction:[UIAlertAction actionWithTitle:@"接管控制" style:UIAlertActionStyleDestructive handler:^(UIAlertAction *action) {
        if (handler) handler(@"takeover");
    }]];
    [alert addAction:[UIAlertAction actionWithTitle:@"仅观看" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
        if (handler) handler(@"view");
    }]];
    [self presentViewController:alert animated:YES completion:nil];
}

- (void)session:(LanDeskSession *)session wasTakenOverBy:(NSString *)by message:(NSString *)message {
    UIAlertController *alert = [UIAlertController alertControllerWithTitle:@"连接已被接管"
                                                                   message:message.length > 0 ? message : @"你已被其他控制端接管"
                                                            preferredStyle:UIAlertControllerStyleAlert];
    [alert addAction:[UIAlertAction actionWithTitle:@"知道了" style:UIAlertActionStyleDefault handler:nil]];
    [self presentViewController:alert animated:YES completion:nil];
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


#pragma mark - Control sheet

- (void)showControlSheet {
    [self dismissKeyboardInput];
    if (self.toolsOverlay == nil) {
        [self buildControlSheet];
    }
    self.toolsPage = @"root";
    [self renderControlPage];
    self.toolsOverlay.hidden = NO;
    [self.view bringSubviewToFront:self.toolsOverlay];
    [self.view layoutIfNeeded];
    self.toolsSheet.transform = CGAffineTransformMakeTranslation(0, self.toolsSheet.bounds.size.height);
    [UIView animateWithDuration:0.22 animations:^{
        self.toolsSheet.transform = CGAffineTransformIdentity;
    }];
}

- (void)closeControlSheet {
    [self dismissControlSheet];
}

- (void)dismissControlSheet {
    if (self.toolsOverlay == nil || self.toolsOverlay.hidden) {
        return;
    }
    [UIView animateWithDuration:0.18 animations:^{
        self.toolsSheet.transform = CGAffineTransformMakeTranslation(0, self.toolsSheet.bounds.size.height);
    } completion:^(BOOL finished) {
        self.toolsOverlay.hidden = YES;
        self.toolsSheet.transform = CGAffineTransformIdentity;
    }];
}

- (void)buildControlSheet {
    UIView *overlay = [[UIView alloc] initWithFrame:self.view.bounds];
    overlay.backgroundColor = [UIColor clearColor];
    overlay.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
    overlay.hidden = YES;
    [self.view addSubview:overlay];
    self.toolsOverlay = overlay;

    UIControl *backdrop = [[UIControl alloc] initWithFrame:overlay.bounds];
    backdrop.backgroundColor = [UIColor colorWithWhite:0.0 alpha:0.58];
    backdrop.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
    [backdrop addTarget:self action:@selector(closeControlSheet) forControlEvents:UIControlEventTouchUpInside];
    [overlay addSubview:backdrop];

    UIView *sheet = [[UIView alloc] init];
    sheet.backgroundColor = ldColor(0x1C1C1E);
    sheet.layer.cornerRadius = 20.0;
    sheet.layer.masksToBounds = YES;
    sheet.translatesAutoresizingMaskIntoConstraints = NO;
    [overlay addSubview:sheet];
    self.toolsSheet = sheet;

    UIView *handle = [[UIView alloc] init];
    handle.backgroundColor = ldColor(0x3A3A3C);
    handle.layer.cornerRadius = 2.0;
    handle.translatesAutoresizingMaskIntoConstraints = NO;
    [sheet addSubview:handle];

    UIView *header = [[UIView alloc] init];
    header.translatesAutoresizingMaskIntoConstraints = NO;
    [sheet addSubview:header];

    UIButton *back = [UIButton buttonWithType:UIButtonTypeCustom];
    [back setTitle:@"‹" forState:UIControlStateNormal];
    [back setTitleColor:ldColor(0xFFFFFF) forState:UIControlStateNormal];
    back.titleLabel.font = [UIFont systemFontOfSize:28 weight:UIFontWeightMedium];
    back.translatesAutoresizingMaskIntoConstraints = NO;
    [back addTarget:self action:@selector(controlSheetBackTapped) forControlEvents:UIControlEventTouchUpInside];
    [header addSubview:back];
    self.toolsBackButton = back;

    UILabel *title = [[UILabel alloc] init];
    title.text = @"操作";
    title.textColor = ldColor(0xFFFFFF);
    title.font = [UIFont systemFontOfSize:18 weight:UIFontWeightBold];
    title.textAlignment = NSTextAlignmentCenter;
    title.translatesAutoresizingMaskIntoConstraints = NO;
    [header addSubview:title];
    self.toolsTitleLabel = title;

    UIButton *close = [UIButton buttonWithType:UIButtonTypeCustom];
    [close setTitle:@"×" forState:UIControlStateNormal];
    [close setTitleColor:ldColor(0xB3B3B8) forState:UIControlStateNormal];
    close.titleLabel.font = [UIFont systemFontOfSize:22 weight:UIFontWeightMedium];
    close.translatesAutoresizingMaskIntoConstraints = NO;
    [close addTarget:self action:@selector(closeControlSheet) forControlEvents:UIControlEventTouchUpInside];
    [header addSubview:close];

    UIScrollView *scroll = [[UIScrollView alloc] init];
    scroll.translatesAutoresizingMaskIntoConstraints = NO;
    scroll.showsVerticalScrollIndicator = NO;
    scroll.alwaysBounceVertical = YES;
    [sheet addSubview:scroll];

    UIStackView *content = [[UIStackView alloc] init];
    content.axis = UILayoutConstraintAxisVertical;
    content.spacing = 10.0;
    content.alignment = UIStackViewAlignmentFill;
    content.translatesAutoresizingMaskIntoConstraints = NO;
    [scroll addSubview:content];
    self.toolsContentStack = content;

    [NSLayoutConstraint activateConstraints:@[
        [sheet.leadingAnchor constraintEqualToAnchor:overlay.leadingAnchor],
        [sheet.trailingAnchor constraintEqualToAnchor:overlay.trailingAnchor],
        [sheet.bottomAnchor constraintEqualToAnchor:overlay.bottomAnchor],
        [sheet.heightAnchor constraintEqualToAnchor:overlay.heightAnchor multiplier:0.86],
        [handle.topAnchor constraintEqualToAnchor:sheet.topAnchor constant:8.0],
        [handle.centerXAnchor constraintEqualToAnchor:sheet.centerXAnchor],
        [handle.widthAnchor constraintEqualToConstant:40.0],
        [handle.heightAnchor constraintEqualToConstant:4.0],
        [header.topAnchor constraintEqualToAnchor:handle.bottomAnchor constant:6.0],
        [header.leadingAnchor constraintEqualToAnchor:sheet.leadingAnchor],
        [header.trailingAnchor constraintEqualToAnchor:sheet.trailingAnchor],
        [header.heightAnchor constraintEqualToConstant:44.0],
        [back.leadingAnchor constraintEqualToAnchor:header.leadingAnchor constant:8.0],
        [back.centerYAnchor constraintEqualToAnchor:header.centerYAnchor],
        [back.widthAnchor constraintEqualToConstant:44.0],
        [back.heightAnchor constraintEqualToConstant:44.0],
        [title.centerXAnchor constraintEqualToAnchor:header.centerXAnchor],
        [title.centerYAnchor constraintEqualToAnchor:header.centerYAnchor],
        [close.trailingAnchor constraintEqualToAnchor:header.trailingAnchor constant:-8.0],
        [close.centerYAnchor constraintEqualToAnchor:header.centerYAnchor],
        [close.widthAnchor constraintEqualToConstant:44.0],
        [close.heightAnchor constraintEqualToConstant:44.0],
        [scroll.topAnchor constraintEqualToAnchor:header.bottomAnchor],
        [scroll.leadingAnchor constraintEqualToAnchor:sheet.leadingAnchor],
        [scroll.trailingAnchor constraintEqualToAnchor:sheet.trailingAnchor],
        [scroll.bottomAnchor constraintEqualToAnchor:sheet.bottomAnchor],
        [content.topAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.topAnchor constant:4.0],
        [content.leadingAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.leadingAnchor constant:16.0],
        [content.trailingAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.trailingAnchor constant:-16.0],
        [content.bottomAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.bottomAnchor constant:-28.0],
        [content.widthAnchor constraintEqualToAnchor:scroll.frameLayoutGuide.widthAnchor constant:-32.0],
    ]];
}

- (void)controlSheetBackTapped {
    self.toolsPage = @"root";
    [self renderControlPage];
}

- (NSString *)controlPageTitle {
    if ([self.toolsPage isEqualToString:@"quality"]) return @"画质";
    if ([self.toolsPage isEqualToString:@"screen"]) return @"屏幕";
    if ([self.toolsPage isEqualToString:@"peripheral"]) return @"外设";
    if ([self.toolsPage isEqualToString:@"security"]) return @"安全";
    if ([self.toolsPage isEqualToString:@"tools"]) return @"工具";
    if ([self.toolsPage isEqualToString:@"power"]) return @"电源操作";
    if ([self.toolsPage isEqualToString:@"more"]) return @"更多";
    return @"操作";
}

- (void)renderControlPage {
    if (self.toolsContentStack == nil) {
        return;
    }
    for (UIView *view in [self.toolsContentStack.arrangedSubviews copy]) {
        [self.toolsContentStack removeArrangedSubview:view];
        [view removeFromSuperview];
    }
    self.toolsTitleLabel.text = [self controlPageTitle];
    self.toolsBackButton.hidden = [self.toolsPage isEqualToString:@"root"];
    if ([self.toolsPage isEqualToString:@"quality"]) {
        [self buildQualityPage];
    } else if ([self.toolsPage isEqualToString:@"screen"]) {
        [self buildScreenPage];
    } else if ([self.toolsPage isEqualToString:@"peripheral"]) {
        [self buildPeripheralPage];
    } else if ([self.toolsPage isEqualToString:@"security"]) {
        [self buildSecurityPage];
    } else if ([self.toolsPage isEqualToString:@"tools"]) {
        [self buildToolsPage];
    } else if ([self.toolsPage isEqualToString:@"power"]) {
        [self buildPowerPage];
    } else if ([self.toolsPage isEqualToString:@"more"]) {
        [self buildMorePage];
    } else {
        [self buildRootPage];
    }
}

- (UILabel *)sheetLabel:(NSString *)text size:(CGFloat)size weight:(UIFontWeight)weight color:(UIColor *)color {
    UILabel *label = [[UILabel alloc] init];
    label.text = text;
    label.font = [UIFont systemFontOfSize:size weight:weight];
    label.textColor = color;
    label.numberOfLines = 0;
    label.translatesAutoresizingMaskIntoConstraints = NO;
    return label;
}

- (void)addSectionLabel:(NSString *)text toStack:(UIStackView *)stack {
    UIView *wrap = [[UIView alloc] init];
    wrap.translatesAutoresizingMaskIntoConstraints = NO;
    UILabel *label = [self sheetLabel:text size:12 weight:UIFontWeightBold color:ldColor(0x8E8E93)];
    [wrap addSubview:label];
    [NSLayoutConstraint activateConstraints:@[
        [label.leadingAnchor constraintEqualToAnchor:wrap.leadingAnchor constant:4.0],
        [label.trailingAnchor constraintEqualToAnchor:wrap.trailingAnchor constant:-4.0],
        [label.topAnchor constraintEqualToAnchor:wrap.topAnchor constant:8.0],
        [label.bottomAnchor constraintEqualToAnchor:wrap.bottomAnchor constant:-2.0],
    ]];
    [stack addArrangedSubview:wrap];
}

- (UIView *)sheetGroupWithRows:(NSArray<UIView *> *)rows {
    UIView *group = [[UIView alloc] init];
    group.backgroundColor = ldColor(0x2C2C2E);
    group.layer.cornerRadius = 14.0;
    group.layer.masksToBounds = YES;
    group.translatesAutoresizingMaskIntoConstraints = NO;
    NSMutableArray<UIView *> *views = [NSMutableArray array];
    for (NSUInteger i = 0; i < rows.count; i++) {
        [views addObject:rows[i]];
        if (i + 1 < rows.count) {
            UIView *line = [[UIView alloc] init];
            line.backgroundColor = ldColor(0x3A3A3C);
            line.translatesAutoresizingMaskIntoConstraints = NO;
            [line.heightAnchor constraintEqualToConstant:0.5].active = YES;
            [views addObject:line];
        }
    }
    UIStackView *stack = [[UIStackView alloc] initWithArrangedSubviews:views];
    stack.axis = UILayoutConstraintAxisVertical;
    stack.spacing = 0.0;
    stack.alignment = UIStackViewAlignmentFill;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    [group addSubview:stack];
    [NSLayoutConstraint activateConstraints:@[
        [stack.topAnchor constraintEqualToAnchor:group.topAnchor],
        [stack.leadingAnchor constraintEqualToAnchor:group.leadingAnchor],
        [stack.trailingAnchor constraintEqualToAnchor:group.trailingAnchor],
        [stack.bottomAnchor constraintEqualToAnchor:group.bottomAnchor],
    ]];
    return group;
}

- (LDSheetRow *)sheetRowWithTitle:(NSString *)title subtitle:(NSString *)subtitle accessory:(UIView *)accessory handler:(void (^)(void))handler {
    LDSheetRow *row = [[LDSheetRow alloc] init];
    row.translatesAutoresizingMaskIntoConstraints = NO;
    row.backgroundColor = [UIColor clearColor];
    row.onTap = handler;
    UILabel *titleLabel = [self sheetLabel:title size:15 weight:UIFontWeightSemibold color:ldColor(0xFFFFFF)];
    NSArray<UIView *> *labels = subtitle.length > 0 ? @[titleLabel, [self sheetLabel:subtitle size:12 weight:UIFontWeightRegular color:ldColor(0x8E8E93)]] : @[titleLabel];
    UIStackView *textStack = [[UIStackView alloc] initWithArrangedSubviews:labels];
    textStack.axis = UILayoutConstraintAxisVertical;
    textStack.spacing = 2.0;
    textStack.translatesAutoresizingMaskIntoConstraints = NO;
    [row addSubview:textStack];
    UIView *right = accessory;
    if (right == nil && handler != nil) {
        right = [self sheetLabel:@"›" size:20 weight:UIFontWeightMedium color:ldColor(0x8E8E93)];
    }
    NSMutableArray<NSLayoutConstraint *> *constraints = [NSMutableArray array];
    [constraints addObjectsFromArray:@[
        [textStack.leadingAnchor constraintEqualToAnchor:row.leadingAnchor constant:14.0],
        [textStack.topAnchor constraintEqualToAnchor:row.topAnchor constant:10.0],
        [textStack.bottomAnchor constraintEqualToAnchor:row.bottomAnchor constant:-10.0],
        [row.heightAnchor constraintGreaterThanOrEqualToConstant:54.0],
    ]];
    if (right != nil) {
        right.translatesAutoresizingMaskIntoConstraints = NO;
        [row addSubview:right];
        [constraints addObjectsFromArray:@[
            [right.trailingAnchor constraintEqualToAnchor:row.trailingAnchor constant:-14.0],
            [right.centerYAnchor constraintEqualToAnchor:row.centerYAnchor],
            [textStack.trailingAnchor constraintLessThanOrEqualToAnchor:right.leadingAnchor constant:-8.0],
        ]];
    } else {
        [constraints addObject:[textStack.trailingAnchor constraintLessThanOrEqualToAnchor:row.trailingAnchor constant:-14.0]];
    }
    [NSLayoutConstraint activateConstraints:constraints];
    return row;
}

- (LDSheetSwitch *)sheetSwitch:(BOOL)on handler:(void (^)(BOOL on))handler {
    LDSheetSwitch *sw = [[LDSheetSwitch alloc] init];
    sw.on = on;
    sw.onChange = handler;
    return sw;
}

- (LDSheetSegmented *)sheetSegmented:(NSArray<NSString *> *)items selected:(NSInteger)selected handler:(void (^)(NSInteger index))handler {
    LDSheetSegmented *seg = [[LDSheetSegmented alloc] initWithItems:items];
    seg.selectedSegmentIndex = selected;
    seg.onChange = handler;
    seg.translatesAutoresizingMaskIntoConstraints = NO;
    [seg.widthAnchor constraintEqualToConstant:150.0].active = YES;
    [seg.heightAnchor constraintEqualToConstant:34.0].active = YES;
    return seg;
}

- (UIScrollView *)sheetChipRow:(NSArray<NSString *> *)labels values:(NSArray<NSString *> *)values selected:(NSString *)selected handler:(void (^)(NSString *value))handler {
    UIScrollView *scroll = [[UIScrollView alloc] init];
    scroll.translatesAutoresizingMaskIntoConstraints = NO;
    scroll.showsHorizontalScrollIndicator = NO;
    scroll.alwaysBounceHorizontal = YES;
    UIStackView *row = [[UIStackView alloc] init];
    row.axis = UILayoutConstraintAxisHorizontal;
    row.spacing = 8.0;
    row.translatesAutoresizingMaskIntoConstraints = NO;
    [scroll addSubview:row];
    for (NSUInteger i = 0; i < labels.count && i < values.count; i++) {
        LDSheetButton *button = [[LDSheetButton alloc] init];
        [button setTitle:labels[i] forState:UIControlStateNormal];
        [button setTitleColor:ldColor(0xFFFFFF) forState:UIControlStateNormal];
        button.titleLabel.font = [UIFont systemFontOfSize:13 weight:UIFontWeightSemibold];
        button.contentEdgeInsets = UIEdgeInsetsMake(0.0, 14.0, 0.0, 14.0);
        button.layer.cornerRadius = 18.0;
        button.layer.masksToBounds = YES;
        BOOL isSelected = [values[i] isEqualToString:selected];
        button.backgroundColor = isSelected ? ldColor(0x0A84FF) : ldColor(0x2C2C2E);
        [button.heightAnchor constraintEqualToConstant:36.0].active = YES;
        NSString *value = values[i];
        button.onTap = ^{
            if (handler != nil) {
                handler(value);
            }
        };
        [row addArrangedSubview:button];
    }
    [NSLayoutConstraint activateConstraints:@[
        [row.topAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.topAnchor],
        [row.bottomAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.bottomAnchor],
        [row.leadingAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.leadingAnchor],
        [row.trailingAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.trailingAnchor],
        [row.heightAnchor constraintEqualToAnchor:scroll.frameLayoutGuide.heightAnchor],
        [scroll.heightAnchor constraintEqualToConstant:36.0],
    ]];
    return scroll;
}

- (LDSheetButton *)sheetActionCard:(NSString *)title symbol:(NSString *)symbol danger:(BOOL)danger active:(BOOL)active handler:(void (^)(void))handler {
    LDSheetButton *card = [[LDSheetButton alloc] init];
    card.translatesAutoresizingMaskIntoConstraints = NO;
    card.backgroundColor = danger ? ldColor(0xFF3B30) : (active ? ldColor(0x0A84FF) : ldColor(0x2C2C2E));
    card.layer.cornerRadius = 16.0;
    card.layer.masksToBounds = YES;
    UIImage *image = [UIImage systemImageNamed:symbol] ?: [UIImage systemImageNamed:@"square.grid.2x2"];
    UIImageView *icon = [[UIImageView alloc] initWithImage:image];
    icon.tintColor = [UIColor whiteColor];
    icon.contentMode = UIViewContentModeScaleAspectFit;
    icon.translatesAutoresizingMaskIntoConstraints = NO;
    [card addSubview:icon];
    UILabel *label = [self sheetLabel:title size:12 weight:UIFontWeightSemibold color:[UIColor whiteColor]];
    label.textAlignment = NSTextAlignmentCenter;
    [card addSubview:label];
    [NSLayoutConstraint activateConstraints:@[
        [card.widthAnchor constraintEqualToConstant:86.0],
        [card.heightAnchor constraintEqualToConstant:92.0],
        [icon.topAnchor constraintEqualToAnchor:card.topAnchor constant:14.0],
        [icon.centerXAnchor constraintEqualToAnchor:card.centerXAnchor],
        [icon.widthAnchor constraintEqualToConstant:26.0],
        [icon.heightAnchor constraintEqualToConstant:26.0],
        [label.topAnchor constraintEqualToAnchor:icon.bottomAnchor constant:8.0],
        [label.leadingAnchor constraintEqualToAnchor:card.leadingAnchor constant:4.0],
        [label.trailingAnchor constraintEqualToAnchor:card.trailingAnchor constant:-4.0],
    ]];
    card.onTap = handler;
    return card;
}

- (void)buildRootPage {
    UIScrollView *hscroll = [[UIScrollView alloc] init];
    hscroll.translatesAutoresizingMaskIntoConstraints = NO;
    hscroll.showsHorizontalScrollIndicator = NO;
    hscroll.alwaysBounceHorizontal = YES;
    UIStackView *cards = [[UIStackView alloc] init];
    cards.axis = UILayoutConstraintAxisHorizontal;
    cards.spacing = 8.0;
    cards.translatesAutoresizingMaskIntoConstraints = NO;
    [hscroll addSubview:cards];
    __weak typeof(self) weakSelf = self;
    [cards addArrangedSubview:[self sheetActionCard:@"退出远控" symbol:@"power" danger:YES active:NO handler:^{
        [weakSelf dismissControlSheet];
        [weakSelf disconnectAndFinish];
    }]];
    [cards addArrangedSubview:[self sheetActionCard:@"旋转屏幕" symbol:@"rotate.right" danger:NO active:NO handler:^{
        weakSelf.toolsPage = @"screen";
        [weakSelf renderControlPage];
    }]];
    [cards addArrangedSubview:[self sheetActionCard:@"键盘" symbol:@"keyboard" danger:NO active:NO handler:^{
        [weakSelf dismissControlSheet];
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.22 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
            [weakSelf showKeyboardInput];
        });
    }]];
    [cards addArrangedSubview:[self sheetActionCard:@"缩放" symbol:@"magnifyingglass" danger:NO active:NO handler:^{
        weakSelf.toolsPage = @"screen";
        [weakSelf renderControlPage];
    }]];
    [cards addArrangedSubview:[self sheetActionCard:@"游戏模式" symbol:@"gamecontroller" danger:NO active:self.gameMode handler:^{
        [weakSelf toggleGameMode];
        [weakSelf renderControlPage];
    }]];
    [cards addArrangedSubview:[self sheetActionCard:@"发送文件" symbol:@"folder" danger:NO active:NO handler:^{
        [weakSelf dismissControlSheet];
        [weakSelf pickFiles];
    }]];
    [cards addArrangedSubview:[self sheetActionCard:@"显示桌面" symbol:@"desktopcomputer" danger:NO active:NO handler:^{
        [[LanDeskSession sharedSession] sendCombo:@[@"win", @"d"]];
    }]];
    [cards addArrangedSubview:[self sheetActionCard:@"切换窗口" symbol:@"rectangle.on.rectangle" danger:NO active:NO handler:^{
        [[LanDeskSession sharedSession] sendCombo:@[@"alt", @"tab"]];
    }]];
    [cards addArrangedSubview:[self sheetActionCard:@"任务管理器" symbol:@"list.bullet.rectangle" danger:NO active:NO handler:^{
        [[LanDeskSession sharedSession] sendCombo:@[@"ctrl", @"shift", @"esc"]];
    }]];
    [cards addArrangedSubview:[self sheetActionCard:@"截图" symbol:@"camera" danger:NO active:NO handler:^{
        [[LanDeskSession sharedSession] sendKey:@"tap" key:@"printscreen"];
    }]];
    [cards addArrangedSubview:[self sheetActionCard:@"锁定电脑" symbol:@"lock" danger:NO active:NO handler:^{
        [[LanDeskSession sharedSession] sendCombo:@[@"win", @"l"]];
    }]];
    [NSLayoutConstraint activateConstraints:@[
        [cards.topAnchor constraintEqualToAnchor:hscroll.contentLayoutGuide.topAnchor],
        [cards.bottomAnchor constraintEqualToAnchor:hscroll.contentLayoutGuide.bottomAnchor],
        [cards.leadingAnchor constraintEqualToAnchor:hscroll.contentLayoutGuide.leadingAnchor],
        [cards.trailingAnchor constraintEqualToAnchor:hscroll.contentLayoutGuide.trailingAnchor],
        [cards.heightAnchor constraintEqualToAnchor:hscroll.frameLayoutGuide.heightAnchor],
        [hscroll.heightAnchor constraintEqualToConstant:92.0],
    ]];
    [self.toolsContentStack addArrangedSubview:hscroll];

    [self addSectionLabel:@"操作" toStack:self.toolsContentStack];
    LDSheetSwitch *gameSwitch = [self sheetSwitch:self.gameMode handler:^(BOOL on) {
        if (on != weakSelf.gameMode) {
            [weakSelf toggleGameMode];
        }
        [weakSelf renderControlPage];
    }];
    LDSheetRow *gameRow = [self sheetRowWithTitle:@"游戏模式" subtitle:@"低延迟 + 全画质 + 手柄输入" accessory:gameSwitch handler:nil];
    LDSheetSegmented *touchSeg = [self sheetSegmented:@[@"屏幕触控", @"鼠标指针"] selected:self.pointerMode ? 1 : 0 handler:^(NSInteger index) {
        weakSelf.pointerMode = index == 1;
        weakSelf.remoteView.pointerMode = weakSelf.pointerMode;
        [weakSelf renderControlPage];
        [weakSelf showHint:weakSelf.pointerMode ? @"鼠标指针模式" : @"屏幕触控模式"];
    }];
    LDSheetRow *touchRow = [self sheetRowWithTitle:@"触控方式" subtitle:self.pointerMode ? @"拖动移动指针，点击执行左键" : @"点哪里就点哪里，直接触控屏幕" accessory:touchSeg handler:nil];
    LDSheetSwitch *mouseSwitch = [self sheetSwitch:self.mouseButtonsVisible handler:^(BOOL on) {
        weakSelf.mouseButtonsVisible = on;
        [weakSelf updateMouseButtonsVisibility];
    }];
    LDSheetRow *mouseRow = [self sheetRowWithTitle:@"显示鼠标按键" subtitle:@"在画面右下角显示左键 / 右键 / 中键" accessory:mouseSwitch handler:nil];
    [self.toolsContentStack addArrangedSubview:[self sheetGroupWithRows:@[gameRow, touchRow, mouseRow]]];

    [self addSectionLabel:@"更多" toStack:self.toolsContentStack];
    NSArray<NSArray<NSString *> *> *items = @[
        @[@"画质", [self qualitySummary], @"quality"],
        @[@"屏幕", [self screenSummary], @"screen"],
        @[@"外设", [self peripheralSummary], @"peripheral"],
        @[@"安全", @"锁定、剪贴板与系统快捷键", @"security"],
        @[@"工具", @"文件、键盘与快捷操作", @"tools"],
        @[@"电源操作", @"锁定、睡眠、重启、关机与远程开机", @"power"],
        @[@"更多", @"关于与断开连接", @"more"],
    ];
    NSMutableArray<UIView *> *rows = [NSMutableArray array];
    for (NSArray<NSString *> *item in items) {
        NSString *page = item[2];
        LDSheetRow *row = [self sheetRowWithTitle:item[0] subtitle:item[1] accessory:nil handler:^{
            weakSelf.toolsPage = page;
            [weakSelf renderControlPage];
        }];
        [rows addObject:row];
    }
    [self.toolsContentStack addArrangedSubview:[self sheetGroupWithRows:rows]];
}

- (NSString *)qualitySummary {
    return [NSString stringWithFormat:@"%@ · %ld 帧", [self qualityLabelForNet:self.currentQuality], (long)self.currentFps];
}

- (NSString *)resolutionLabel:(NSString *)value {
    if ([value isEqualToString:@"4k"]) return @"4K";
    if ([value isEqualToString:@"1440p"]) return @"2K";
    if ([value isEqualToString:@"1080p"]) return @"1080p";
    if ([value isEqualToString:@"720p"]) return @"720p";
    if ([value isEqualToString:@"540p"]) return @"540p";
    return @"原始";
}

- (NSString *)screenSummary {
    return [NSString stringWithFormat:@"%@ · %@", [self resolutionLabel:self.currentResolution], [self rotationModeLabel]];
}

- (NSString *)peripheralSummary {
    return [NSString stringWithFormat:@"游戏模式%@ · %@", self.gameMode ? @"开" : @"关", self.pointerMode ? @"鼠标指针" : @"屏幕触控"];
}

- (void)buildQualityPage {
    __weak typeof(self) weakSelf = self;
    [self addSectionLabel:@"帧率与画面" toStack:self.toolsContentStack];
    NSArray<NSString *> *fpsLabels = @[@"60 帧", @"90 帧", @"120 帧", @"144 帧", @"165 帧", @"180 帧", @"240 帧"];
    NSArray<NSString *> *fpsValues = @[@"60", @"90", @"120", @"144", @"165", @"180", @"240"];
    [self.toolsContentStack addArrangedSubview:[self sheetChipRow:fpsLabels values:fpsValues selected:[NSString stringWithFormat:@"%ld", (long)self.currentFps] handler:^(NSString *value) {
        NSInteger fps = [value integerValue];
        if ([[LanDeskSession sharedSession] setFps:fps]) {
            weakSelf.currentFps = fps;
            [weakSelf renderControlPage];
            [weakSelf showHint:[NSString stringWithFormat:@"已切换 %ld FPS", (long)fps]];
        }
    }]];

    [self addSectionLabel:@"预设画质" toStack:self.toolsContentStack];
    NSArray<NSString *> *qualityLabels = @[@"流畅 2M", @"均衡 4M", @"高清 8M", @"超清 14M", @"原画 30M"];
    NSArray<NSString *> *qualityValues = @[@"low", @"medium", @"high", @"ultra", @"original"];
    [self.toolsContentStack addArrangedSubview:[self sheetChipRow:qualityLabels values:qualityValues selected:self.currentQuality handler:^(NSString *value) {
        weakSelf.currentQuality = value;
        weakSelf.netQuality = value;
        [[LanDeskSession sharedSession] setVideoQuality:value];
        [weakSelf renderControlPage];
        [weakSelf showHint:[NSString stringWithFormat:@"画质：%@", [weakSelf qualityLabelForNet:value]]];
    }]];

    [self addSectionLabel:@"色彩模式" toStack:self.toolsContentStack];
    LDSheetSegmented *colorSeg = [self sheetSegmented:@[@"常规 4:2:0", @"真彩 4:4:4"] selected:[self.currentColorMode isEqualToString:@"444"] ? 1 : 0 handler:^(NSInteger index) {
        weakSelf.currentColorMode = index == 1 ? @"444" : @"420";
        [[LanDeskSession sharedSession] setVideo:@"color_mode" value:weakSelf.currentColorMode];
        [weakSelf renderControlPage];
        [weakSelf showHint:index == 1 ? @"色彩：真彩 4:4:4" : @"色彩：常规 4:2:0"];
    }];
    colorSeg.translatesAutoresizingMaskIntoConstraints = NO;
    [self.toolsContentStack addArrangedSubview:colorSeg];

    [self addSectionLabel:@"分辨率" toStack:self.toolsContentStack];
    NSArray<NSString *> *resLabels = @[@"原始", @"4K", @"2K", @"1080p", @"720p", @"540p"];
    NSArray<NSString *> *resValues = @[@"native", @"4k", @"1440p", @"1080p", @"720p", @"540p"];
    [self.toolsContentStack addArrangedSubview:[self sheetChipRow:resLabels values:resValues selected:self.currentResolution handler:^(NSString *value) {
        weakSelf.currentResolution = value;
        [[LanDeskSession sharedSession] setVideo:@"resolution" value:value];
        [weakSelf renderControlPage];
        [weakSelf showHint:[NSString stringWithFormat:@"分辨率：%@", [weakSelf resolutionLabel:value]]];
    }]];

    [self addSectionLabel:@"视频编码" toStack:self.toolsContentStack];
    LDSheetSegmented *codecSeg = [self sheetSegmented:@[@"标准 H.264", @"图片 JPEG"] selected:[self.currentCodec isEqualToString:@"jpeg"] ? 1 : 0 handler:^(NSInteger index) {
        weakSelf.currentCodec = index == 0 ? @"h264" : @"jpeg";
        [[LanDeskSession sharedSession] setVideo:@"codec" value:weakSelf.currentCodec];
        [weakSelf renderControlPage];
        [weakSelf showHint:index == 0 ? @"编码：H.264" : @"编码：JPEG"];
    }];
    codecSeg.translatesAutoresizingMaskIntoConstraints = NO;
    [self.toolsContentStack addArrangedSubview:codecSeg];

    LDSheetSwitch *hwSwitch = [self sheetSwitch:self.hardwareEncoding handler:^(BOOL on) {
        weakSelf.hardwareEncoding = on;
        [[LanDeskSession sharedSession] setVideo:@"hardware" value:@(on)];
        [weakSelf showHint:on ? @"已开启硬件编码" : @"已关闭硬件编码"];
    }];
    LDSheetRow *hwRow = [self sheetRowWithTitle:@"硬件编码" subtitle:@"优先使用显卡编码，失败时自动回退软件编码" accessory:hwSwitch handler:nil];
    [self.toolsContentStack addArrangedSubview:[self sheetGroupWithRows:@[hwRow]]];
}

- (UIView *)sheetZoomStepper {
    UIView *holder = [[UIView alloc] init];
    holder.translatesAutoresizingMaskIntoConstraints = NO;
    UIStackView *stack = [[UIStackView alloc] init];
    stack.axis = UILayoutConstraintAxisHorizontal;
    stack.spacing = 8.0;
    stack.alignment = UIStackViewAlignmentCenter;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    [holder addSubview:stack];
    __weak typeof(self) weakSelf = self;
    LDSheetButton *minus = [[LDSheetButton alloc] init];
    [minus setTitle:@"−" forState:UIControlStateNormal];
    [minus setTitleColor:ldColor(0xFFFFFF) forState:UIControlStateNormal];
    minus.titleLabel.font = [UIFont systemFontOfSize:18 weight:UIFontWeightSemibold];
    minus.backgroundColor = ldColor(0x3A3A3C);
    minus.layer.cornerRadius = 15.0;
    [minus.widthAnchor constraintEqualToConstant:30.0].active = YES;
    [minus.heightAnchor constraintEqualToConstant:30.0].active = YES;
    minus.onTap = ^{
        [weakSelf.remoteView zoomOut];
        [weakSelf renderControlPage];
    };
    UILabel *value = [self sheetLabel:[NSString stringWithFormat:@"%ld%%", (long)llround(weakSelf.remoteView.zoom * 100.0)] size:13 weight:UIFontWeightSemibold color:ldColor(0xFFFFFF)];
    value.textAlignment = NSTextAlignmentCenter;
    [value.widthAnchor constraintEqualToConstant:48.0].active = YES;
    LDSheetButton *plus = [[LDSheetButton alloc] init];
    [plus setTitle:@"+" forState:UIControlStateNormal];
    [plus setTitleColor:ldColor(0xFFFFFF) forState:UIControlStateNormal];
    plus.titleLabel.font = [UIFont systemFontOfSize:18 weight:UIFontWeightSemibold];
    plus.backgroundColor = ldColor(0x3A3A3C);
    plus.layer.cornerRadius = 15.0;
    [plus.widthAnchor constraintEqualToConstant:30.0].active = YES;
    [plus.heightAnchor constraintEqualToConstant:30.0].active = YES;
    plus.onTap = ^{
        [weakSelf.remoteView zoomIn];
        [weakSelf renderControlPage];
    };
    [stack addArrangedSubview:minus];
    [stack addArrangedSubview:value];
    [stack addArrangedSubview:plus];
    [NSLayoutConstraint activateConstraints:@[
        [stack.topAnchor constraintEqualToAnchor:holder.topAnchor],
        [stack.bottomAnchor constraintEqualToAnchor:holder.bottomAnchor],
        [stack.leadingAnchor constraintEqualToAnchor:holder.leadingAnchor],
        [stack.trailingAnchor constraintEqualToAnchor:holder.trailingAnchor],
    ]];
    return holder;
}

- (void)buildScreenPage {
    __weak typeof(self) weakSelf = self;
    [self addSectionLabel:@"显示" toStack:self.toolsContentStack];
    NSArray<NSString *> *resLabels = @[@"原始", @"4K", @"2K", @"1080p", @"720p", @"540p"];
    NSArray<NSString *> *resValues = @[@"native", @"4k", @"1440p", @"1080p", @"720p", @"540p"];
    [self.toolsContentStack addArrangedSubview:[self sheetChipRow:resLabels values:resValues selected:self.currentResolution handler:^(NSString *value) {
        weakSelf.currentResolution = value;
        [[LanDeskSession sharedSession] setVideo:@"resolution" value:value];
        [weakSelf renderControlPage];
        [weakSelf showHint:[NSString stringWithFormat:@"分辨率：%@", [weakSelf resolutionLabel:value]]];
    }]];
    LDSheetRow *zoomRow = [self sheetRowWithTitle:@"画面缩放" subtitle:[NSString stringWithFormat:@"当前 %ld%%", (long)llround(self.remoteView.zoom * 100.0)] accessory:[self sheetZoomStepper] handler:nil];
    [self.toolsContentStack addArrangedSubview:[self sheetGroupWithRows:@[zoomRow]]];

    [self addSectionLabel:@"旋转" toStack:self.toolsContentStack];
    LDSheetSegmented *rotationSeg = [self sheetSegmented:@[@"跟随系统", @"锁定横屏", @"锁定竖屏"] selected:[self rotationMode] handler:^(NSInteger index) {
        [[NSUserDefaults standardUserDefaults] setInteger:index forKey:@"viewer_rotation_mode"];
        [[NSUserDefaults standardUserDefaults] synchronize];
        [weakSelf applyRotationMode];
        [weakSelf renderControlPage];
        [weakSelf showHint:[NSString stringWithFormat:@"屏幕方向：%@", [weakSelf rotationModeLabel]]];
    }];
    rotationSeg.translatesAutoresizingMaskIntoConstraints = NO;
    [self.toolsContentStack addArrangedSubview:rotationSeg];

    [self addSectionLabel:@"多显示屏" toStack:self.toolsContentStack];
    if (self.monitorCount > 1) {
        NSMutableArray<NSString *> *labels = [NSMutableArray array];
        NSMutableArray<NSString *> *values = [NSMutableArray array];
        for (NSInteger i = 0; i < self.monitorCount; i++) {
            [labels addObject:[NSString stringWithFormat:@"显示屏 %ld", (long)(i + 1)]];
            [values addObject:[NSString stringWithFormat:@"%ld", (long)i]];
        }
        [self.toolsContentStack addArrangedSubview:[self sheetChipRow:labels values:values selected:[NSString stringWithFormat:@"%ld", (long)self.currentMonitor] handler:^(NSString *value) {
            weakSelf.currentMonitor = [value integerValue];
            [[LanDeskSession sharedSession] setMonitor:weakSelf.currentMonitor];
            [weakSelf renderControlPage];
            [weakSelf showHint:[NSString stringWithFormat:@"已切换显示屏 %ld", (long)(weakSelf.currentMonitor + 1)]];
        }]];
    } else {
        LDSheetRow *monitorRow = [self sheetRowWithTitle:@"显示屏 1" subtitle:@"当前只有 1 个显示屏" accessory:nil handler:nil];
        [self.toolsContentStack addArrangedSubview:[self sheetGroupWithRows:@[monitorRow]]];
    }

    [self addSectionLabel:@"刷新率" toStack:self.toolsContentStack];
    NSArray<NSString *> *fpsLabels = @[@"60 帧", @"90 帧", @"120 帧", @"144 帧", @"165 帧", @"180 帧", @"240 帧"];
    NSArray<NSString *> *fpsValues = @[@"60", @"90", @"120", @"144", @"165", @"180", @"240"];
    [self.toolsContentStack addArrangedSubview:[self sheetChipRow:fpsLabels values:fpsValues selected:[NSString stringWithFormat:@"%ld", (long)self.currentFps] handler:^(NSString *value) {
        NSInteger fps = [value integerValue];
        if ([[LanDeskSession sharedSession] setFps:fps]) {
            weakSelf.currentFps = fps;
            [weakSelf renderControlPage];
            [weakSelf showHint:[NSString stringWithFormat:@"已切换 %ld FPS", (long)fps]];
        }
    }]];
}

- (void)buildPeripheralPage {
    __weak typeof(self) weakSelf = self;
    [self addSectionLabel:@"输入设备" toStack:self.toolsContentStack];
    LDSheetRow *keyboardRow = [self sheetRowWithTitle:@"键盘" subtitle:@"打开手机键盘或电脑键盘" accessory:nil handler:^{
        [weakSelf dismissControlSheet];
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.22 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
            [weakSelf showKeyboardInput];
        });
    }];
    LDSheetSegmented *touchSeg = [self sheetSegmented:@[@"屏幕触控", @"鼠标指针"] selected:self.pointerMode ? 1 : 0 handler:^(NSInteger index) {
        weakSelf.pointerMode = index == 1;
        weakSelf.remoteView.pointerMode = weakSelf.pointerMode;
        [weakSelf renderControlPage];
        [weakSelf showHint:weakSelf.pointerMode ? @"鼠标指针模式" : @"屏幕触控模式"];
    }];
    LDSheetRow *touchRow = [self sheetRowWithTitle:@"触控方式" subtitle:self.pointerMode ? @"拖动移动指针，点击执行左键" : @"点哪里就点哪里，直接触控屏幕" accessory:touchSeg handler:nil];
    LDSheetSwitch *mouseSwitch = [self sheetSwitch:self.mouseButtonsVisible handler:^(BOOL on) {
        weakSelf.mouseButtonsVisible = on;
        [weakSelf updateMouseButtonsVisibility];
    }];
    LDSheetRow *mouseRow = [self sheetRowWithTitle:@"显示鼠标按键" subtitle:@"在画面右下角显示左键 / 右键 / 中键" accessory:mouseSwitch handler:nil];
    [self.toolsContentStack addArrangedSubview:[self sheetGroupWithRows:@[keyboardRow, touchRow, mouseRow]]];

    [self addSectionLabel:@"游戏与手柄" toStack:self.toolsContentStack];
    LDSheetSwitch *gameSwitch = [self sheetSwitch:self.gameMode handler:^(BOOL on) {
        if (on != weakSelf.gameMode) {
            [weakSelf toggleGameMode];
        }
        [weakSelf renderControlPage];
    }];
    LDSheetRow *gameRow = [self sheetRowWithTitle:@"游戏模式" subtitle:@"低延迟 + 全画质 + 手柄输入" accessory:gameSwitch handler:nil];
    LDSheetRow *padRow = [self sheetRowWithTitle:@"手柄状态" subtitle:self.gamepadAvailable ? @"已检测到手柄，可直接使用" : @"未检测到手柄" accessory:nil handler:nil];
    [self.toolsContentStack addArrangedSubview:[self sheetGroupWithRows:@[gameRow, padRow]]];
}

- (void)buildSecurityPage {
    __weak typeof(self) weakSelf = self;
    [self addSectionLabel:@"安全" toStack:self.toolsContentStack];
    LDSheetRow *lockRow = [self sheetRowWithTitle:@"锁定电脑" subtitle:@"立即锁定远端 Windows 桌面" accessory:nil handler:^{
        [[LanDeskSession sharedSession] sendCombo:@[@"win", @"l"]];
    }];
    LDSheetRow *taskRow = [self sheetRowWithTitle:@"任务管理器" subtitle:@"打开远端任务管理器" accessory:nil handler:^{
        [[LanDeskSession sharedSession] sendCombo:@[@"ctrl", @"shift", @"esc"]];
    }];
    LDSheetRow *closeRow = [self sheetRowWithTitle:@"关闭窗口" subtitle:@"向当前窗口发送 Alt+F4" accessory:nil handler:^{
        [[LanDeskSession sharedSession] sendCombo:@[@"alt", @"f4"]];
    }];
    LDSheetSwitch *clipSwitch = [self sheetSwitch:self.clipboardSyncEnabled handler:^(BOOL on) {
        weakSelf.clipboardSyncEnabled = on;
        [weakSelf showHint:on ? @"已开启剪贴板同步" : @"已关闭剪贴板同步"];
    }];
    LDSheetRow *clipRow = [self sheetRowWithTitle:@"同步剪贴板" subtitle:@"本机与电脑复制粘贴自动同步" accessory:clipSwitch handler:nil];
    [self.toolsContentStack addArrangedSubview:[self sheetGroupWithRows:@[lockRow, taskRow, closeRow, clipRow]]];

    [self addSectionLabel:@"系统快捷操作" toStack:self.toolsContentStack];
    NSArray<NSArray<NSString *> *> *shortcuts = @[
        @[@"发送开始键", @"Win", @"win"],
        @[@"退出键", @"Esc", @"esc"],
        @[@"制表键", @"Tab", @"tab"],
        @[@"回车", @"Enter", @"enter"],
        @[@"退格", @"Backspace", @"backspace"],
        @[@"截图", @"Print Screen", @"printscreen"],
    ];
    NSMutableArray<UIView *> *rows = [NSMutableArray array];
    for (NSArray<NSString *> *item in shortcuts) {
        NSString *key = item[2];
        LDSheetRow *row = [self sheetRowWithTitle:item[0] subtitle:item[1] accessory:nil handler:^{
            [[LanDeskSession sharedSession] sendKey:@"tap" key:key];
        }];
        [rows addObject:row];
    }
    NSArray<NSArray<NSString *> *> *combos = @[
        @[@"切换输入法", @"Win + Space", @"win,space"],
        @[@"运行", @"Win + R", @"win,r"],
        @[@"文件资源管理器", @"Win + E", @"win,e"],
        @[@"显示桌面", @"Win + D", @"win,d"],
        @[@"切换窗口", @"Alt + Tab", @"alt,tab"],
    ];
    for (NSArray<NSString *> *item in combos) {
        NSArray<NSString *> *keys = [item[2] componentsSeparatedByString:@","];
        LDSheetRow *row = [self sheetRowWithTitle:item[0] subtitle:item[1] accessory:nil handler:^{
            [[LanDeskSession sharedSession] sendCombo:keys];
        }];
        [rows addObject:row];
    }
    [self.toolsContentStack addArrangedSubview:[self sheetGroupWithRows:rows]];
}

- (void)buildToolsPage {
    __weak typeof(self) weakSelf = self;
    [self addSectionLabel:@"文件与剪贴板" toStack:self.toolsContentStack];
    LDSheetRow *fileRow = [self sheetRowWithTitle:@"发送文件到电脑" subtitle:@"选择本机文件并传输到远端" accessory:nil handler:^{
        [weakSelf dismissControlSheet];
        [weakSelf pickFiles];
    }];
    NSArray<NSArray<NSString *> *> *clipItems = @[
        @[@"复制", @"Ctrl + C", @"ctrl,c"],
        @[@"粘贴", @"Ctrl + V", @"ctrl,v"],
        @[@"剪切", @"Ctrl + X", @"ctrl,x"],
        @[@"撤销", @"Ctrl + Z", @"ctrl,z"],
        @[@"全选", @"Ctrl + A", @"ctrl,a"],
        @[@"保存", @"Ctrl + S", @"ctrl,s"],
    ];
    NSMutableArray<UIView *> *clipRows = [NSMutableArray arrayWithObject:fileRow];
    for (NSArray<NSString *> *item in clipItems) {
        NSArray<NSString *> *keys = [item[2] componentsSeparatedByString:@","];
        LDSheetRow *row = [self sheetRowWithTitle:item[0] subtitle:item[1] accessory:nil handler:^{
            [[LanDeskSession sharedSession] sendCombo:keys];
        }];
        [clipRows addObject:row];
    }
    [self.toolsContentStack addArrangedSubview:[self sheetGroupWithRows:clipRows]];

    [self addSectionLabel:@"画面与键盘" toStack:self.toolsContentStack];
    LDSheetRow *zoomRow = [self sheetRowWithTitle:@"画面缩放" subtitle:@"放大、缩小或还原画面" accessory:nil handler:^{
        weakSelf.toolsPage = @"screen";
        [weakSelf renderControlPage];
    }];
    LDSheetRow *keyboardRow = [self sheetRowWithTitle:@"键盘" subtitle:@"打开手机键盘或电脑键盘" accessory:nil handler:^{
        [weakSelf dismissControlSheet];
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.22 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
            [weakSelf showKeyboardInput];
        });
    }];
    LDSheetRow *qualityRow = [self sheetRowWithTitle:@"画质与帧率" subtitle:[self qualitySummary] accessory:nil handler:^{
        weakSelf.toolsPage = @"quality";
        [weakSelf renderControlPage];
    }];
    [self.toolsContentStack addArrangedSubview:[self sheetGroupWithRows:@[zoomRow, keyboardRow, qualityRow]]];
}

- (void)buildPowerPage {
    [self addSectionLabel:@"电源操作" toStack:self.toolsContentStack];
    __weak typeof(self) weakSelf = self;
    NSArray<NSArray<NSString *> *> *items = @[
        @[@"锁定", @"立即锁定远端 Windows 桌面", @"lock"],
        @[@"睡眠", @"让远端电脑进入睡眠", @"sleep"],
        @[@"注销", @"注销远端当前用户", @"logoff"],
        @[@"重启", @"5 秒倒计时后重启远端电脑", @"reboot"],
        @[@"关机", @"5 秒倒计时后关闭远端电脑", @"shutdown"],
        @[@"远程开机(WOL)", @"向远端网卡发送网络唤醒包", @"wol"],
    ];
    NSMutableArray<UIView *> *rows = [NSMutableArray array];
    for (NSArray<NSString *> *item in items) {
        NSString *action = item[2];
        LDSheetRow *row = [self sheetRowWithTitle:item[0] subtitle:item[1] accessory:nil handler:^{
            if ([action isEqualToString:@"wol"]) {
                [weakSelf sendWakeOnLan];
            } else if ([action isEqualToString:@"shutdown"] || [action isEqualToString:@"reboot"]) {
                [weakSelf confirmCriticalPower:action];
            } else {
                [weakSelf sendPowerAction:action delay:0];
            }
        }];
        [rows addObject:row];
    }
    [self.toolsContentStack addArrangedSubview:[self sheetGroupWithRows:rows]];
    [self addSectionLabel:@"提示" toStack:self.toolsContentStack];
    LDSheetRow *tip = [self sheetRowWithTitle:@"仅观看模式" subtitle:@"仅观看连接无法执行电源操作" accessory:nil handler:nil];
    [self.toolsContentStack addArrangedSubview:[self sheetGroupWithRows:@[tip]]];
}

- (void)confirmCriticalPower:(NSString *)action {
    if (![self.mode isEqualToString:@"control"]) {
        [self showHint:@"当前为仅观看模式，无法操作电脑"];
        return;
    }
    BOOL shutdown = [action isEqualToString:@"shutdown"];
    NSString *label = shutdown ? @"关闭" : @"重启";
    UIAlertController *alert = [UIAlertController alertControllerWithTitle:[NSString stringWithFormat:@"确认%@电脑", label]
                                                                   message:[NSString stringWithFormat:@"将在 5 秒后%@远端电脑，请确认已保存全部工作。\n\n确定继续吗？", label]
                                                            preferredStyle:UIAlertControllerStyleAlert];
    [alert addAction:[UIAlertAction actionWithTitle:@"取消" style:UIAlertActionStyleCancel handler:nil]];
    __weak typeof(self) weakSelf = self;
    [alert addAction:[UIAlertAction actionWithTitle:[NSString stringWithFormat:@"确定%@", label] style:UIAlertActionStyleDestructive handler:^(UIAlertAction *act) {
        [weakSelf sendPowerAction:action delay:5];
    }]];
    [self presentViewController:alert animated:YES completion:nil];
}

- (void)sendPowerAction:(NSString *)action delay:(NSInteger)delay {
    if (![self.mode isEqualToString:@"control"]) {
        [self showHint:@"当前为仅观看模式，无法操作电脑"];
        return;
    }
    [[LanDeskSession sharedSession] sendPower:action delay:delay];
    [self showHint:@"正在执行电源操作…"];
}

- (void)sendWakeOnLan {
    LDHelloInfo *info = [LanDeskSession sharedSession].info;
    NSString *mac = info.mac ?: @"";
    if (mac.length == 0) {
        [self showHint:@"未获取到远端网卡地址，无法发送远程开机包"];
        return;
    }
    [[LanDeskSession sharedSession] sendWol:mac];
    [self showHint:@"正在发送远程开机包…"];
}

- (void)buildMorePage {
    __weak typeof(self) weakSelf = self;
    [self addSectionLabel:@"关于" toStack:self.toolsContentStack];
    LDSheetRow *aboutRow = [self sheetRowWithTitle:@"蓝桌 LanDesk" subtitle:@"版本 2.5.9" accessory:nil handler:nil];
    LDSheetRow *secureRow = [self sheetRowWithTitle:@"安全连接" subtitle:@"支持 TLS 加密与本地密码验证" accessory:nil handler:nil];
    [self.toolsContentStack addArrangedSubview:[self sheetGroupWithRows:@[aboutRow, secureRow]]];

    [self addSectionLabel:@"连接" toStack:self.toolsContentStack];
    LDSheetRow *backRow = [self sheetRowWithTitle:@"返回操作面板" subtitle:@"回到快捷操作" accessory:nil handler:^{
        weakSelf.toolsPage = @"root";
        [weakSelf renderControlPage];
    }];
    LDSheetRow *disconnectRow = [self sheetRowWithTitle:@"断开连接" subtitle:@"退出远控并返回设备列表" accessory:nil handler:^{
        [weakSelf dismissControlSheet];
        [weakSelf disconnectAndFinish];
    }];
    [self.toolsContentStack addArrangedSubview:[self sheetGroupWithRows:@[backRow, disconnectRow]]];
}

- (void)buildMouseButtonsBar {
    UIView *bar = [[UIView alloc] init];
    bar.backgroundColor = [UIColor colorWithWhite:0.08 alpha:0.94];
    bar.layer.cornerRadius = 22.0;
    bar.layer.masksToBounds = YES;
    bar.hidden = YES;
    bar.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:bar];
    self.mouseButtonsBar = bar;
    UIStackView *stack = [[UIStackView alloc] init];
    stack.axis = UILayoutConstraintAxisHorizontal;
    stack.spacing = 6.0;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    [bar addSubview:stack];
    __weak typeof(self) weakSelf = self;
    NSArray<NSArray<NSString *> *> *buttons = @[
        @[@"左键", @"left"],
        @[@"右键", @"right"],
        @[@"中键", @"middle"],
    ];
    for (NSArray<NSString *> *item in buttons) {
        NSString *buttonName = item[1];
        LDSheetButton *button = [[LDSheetButton alloc] init];
        [button setTitle:item[0] forState:UIControlStateNormal];
        [button setTitleColor:ldColor(0xFFFFFF) forState:UIControlStateNormal];
        button.titleLabel.font = [UIFont systemFontOfSize:12 weight:UIFontWeightSemibold];
        button.backgroundColor = ldColor(0x2C2C2E);
        button.layer.cornerRadius = 16.0;
        [button.widthAnchor constraintEqualToConstant:64.0].active = YES;
        [button.heightAnchor constraintEqualToConstant:40.0].active = YES;
        button.onTap = ^{
            RemoteView *view = weakSelf.remoteView;
            [[LanDeskSession sharedSession] sendMouseButton:@"click" button:buttonName x:view.cursorX y:view.cursorY];
        };
        [stack addArrangedSubview:button];
    }
    [NSLayoutConstraint activateConstraints:@[
        [bar.trailingAnchor constraintEqualToAnchor:self.view.trailingAnchor constant:-12.0],
        [bar.bottomAnchor constraintEqualToAnchor:self.bottomBar.topAnchor constant:-8.0],
        [bar.heightAnchor constraintEqualToConstant:44.0],
        [stack.topAnchor constraintEqualToAnchor:bar.topAnchor constant:2.0],
        [stack.bottomAnchor constraintEqualToAnchor:bar.bottomAnchor constant:-2.0],
        [stack.leadingAnchor constraintEqualToAnchor:bar.leadingAnchor constant:4.0],
        [stack.trailingAnchor constraintEqualToAnchor:bar.trailingAnchor constant:-4.0],
    ]];
}

- (void)updateMouseButtonsVisibility {
    if (self.mouseButtonsBar == nil) {
        return;
    }
    BOOL show = self.mouseButtonsVisible && (self.keyboardBar == nil || self.keyboardBar.hidden);
    self.mouseButtonsBar.hidden = !show;
    if (show) {
        [self.view bringSubviewToFront:self.mouseButtonsBar];
    }
}


@end
