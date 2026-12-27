#import "HomeViewController.h"
#import "LanDeskSession.h"
#import "ViewerViewController.h"
#import <QuartzCore/QuartzCore.h>

static UIColor *ldColor(uint32_t hex) {
    return [UIColor colorWithRed:((hex >> 16) & 0xFF) / 255.0
                           green:((hex >> 8) & 0xFF) / 255.0
                            blue:(hex & 0xFF) / 255.0
                           alpha:1.0];
}

@interface LDGradientView : UIView
@property(nonatomic, strong) CAGradientLayer *gradientLayer;
@end

@implementation LDGradientView

- (instancetype)init {
    self = [super init];
    if (self) {
        _gradientLayer = [CAGradientLayer layer];
        _gradientLayer.colors = @[
            (id)ldColor(0x0A84FF).CGColor,
            (id)ldColor(0x32ADE6).CGColor,
        ];
        _gradientLayer.startPoint = CGPointMake(0.0, 0.0);
        _gradientLayer.endPoint = CGPointMake(1.0, 1.0);
        [self.layer addSublayer:_gradientLayer];
    }
    return self;
}

- (void)layoutSubviews {
    [super layoutSubviews];
    self.gradientLayer.frame = self.bounds;
}

@end

@interface HomeViewController () <LDSessionDelegate, UITextFieldDelegate>
@property(nonatomic, strong) UIScrollView *scrollView;
@property(nonatomic, strong) UIStackView *stackView;
@property(nonatomic, strong) UILabel *statusLabel;
@property(nonatomic, strong) UIStackView *hostsStack;
@property(nonatomic, strong) UILabel *discoveryStatusLabel;
@property(nonatomic, strong) UITextField *ipField;
@property(nonatomic, strong) UITextField *portField;
@property(nonatomic, strong) UIButton *fpsButton;
@property(nonatomic, assign) NSInteger selectedFps;
@property(nonatomic, strong) UISegmentedControl *modeControl;
@property(nonatomic, strong) UILabel *modeDescLabel;
@property(nonatomic, strong) UIButton *connectButton;
@property(nonatomic, strong) UIButton *refreshButton;
@property(nonatomic, strong) NSArray<NSDictionary *> *discoveredHosts;
@property(nonatomic, assign) BOOL discovering;
@property(nonatomic, assign) BOOL launchingViewer;
@end

@implementation HomeViewController

- (void)dealloc {
    if ([LanDeskSession sharedSession].delegate == self) {
        [LanDeskSession sharedSession].delegate = nil;
    }
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = ldColor(0xF2F2F7);
    self.discoveredHosts = @[];
    self.selectedFps = [LanDeskSession defaultFps];
    [self buildUI];
    [self loadPrefs];
    [self updateModeDescription];
    [LanDeskSession sharedSession].delegate = self;
}

- (void)viewWillAppear:(BOOL)animated {
    [super viewWillAppear:animated];
    [LanDeskSession sharedSession].delegate = self;
}

- (UIStatusBarStyle)preferredStatusBarStyle {
    return UIStatusBarStyleDarkContent;
}

- (BOOL)shouldAutorotate {
    return YES;
}

- (UIInterfaceOrientationMask)supportedInterfaceOrientations {
    if ([[UIDevice currentDevice] userInterfaceIdiom] == UIUserInterfaceIdiomPad) {
        return UIInterfaceOrientationMaskAll;
    }
    return UIInterfaceOrientationMaskAllButUpsideDown;
}

- (void)viewDidAppear:(BOOL)animated {
    [super viewDidAppear:animated];
    if (self.launchingViewer) {
        self.launchingViewer = NO;
        [self setConnectingUI:NO];
        [self setStatus:@"已断开连接。" color:ldColor(0x8E8E93)];
    } else {
        LDSessionState state = [LanDeskSession sharedSession].state;
        if (state == LDSessionStateConnected || state == LDSessionStateConnecting || state == LDSessionStateAuthenticating) {
            [[LanDeskSession sharedSession] disconnect];
            [self setConnectingUI:NO];
        }
    }
    [self startDiscovery];
}

- (void)viewWillDisappear:(BOOL)animated {
    [super viewWillDisappear:animated];
}

- (UILabel *)labelWithText:(NSString *)text size:(CGFloat)size weight:(UIFontWeight)weight color:(UIColor *)color {
    UILabel *label = [[UILabel alloc] init];
    label.text = text;
    label.font = [UIFont systemFontOfSize:size weight:weight];
    label.textColor = color;
    label.numberOfLines = 0;
    label.translatesAutoresizingMaskIntoConstraints = NO;
    return label;
}

- (UIView *)cardView {
    UIView *view = [[UIView alloc] init];
    view.backgroundColor = [UIColor whiteColor];
    view.layer.cornerRadius = 18.0;
    view.layer.borderWidth = 1.0;
    view.layer.borderColor = ldColor(0xE5E5EA).CGColor;
    view.layer.shadowColor = [UIColor blackColor].CGColor;
    view.layer.shadowOpacity = 0.06;
    view.layer.shadowRadius = 12.0;
    view.layer.shadowOffset = CGSizeMake(0.0, 4.0);
    view.translatesAutoresizingMaskIntoConstraints = NO;
    return view;
}

- (UIButton *)buttonWithTitle:(NSString *)title background:(UIColor *)background color:(UIColor *)color {
    UIButton *button = [UIButton buttonWithType:UIButtonTypeCustom];
    [button setTitle:title forState:UIControlStateNormal];
    [button setTitleColor:color forState:UIControlStateNormal];
    button.titleLabel.font = [UIFont systemFontOfSize:15 weight:UIFontWeightSemibold];
    button.backgroundColor = background;
    button.layer.cornerRadius = 14.0;
    button.translatesAutoresizingMaskIntoConstraints = NO;
    return button;
}

- (UITextField *)fieldWithPlaceholder:(NSString *)placeholder {
    UITextField *field = [[UITextField alloc] init];
    field.backgroundColor = ldColor(0xF2F2F7);
    field.textColor = ldColor(0x1C1C1E);
    field.tintColor = ldColor(0x0A84FF);
    field.font = [UIFont systemFontOfSize:15];
    field.layer.cornerRadius = 12.0;
    field.layer.borderWidth = 1.0;
    field.layer.borderColor = ldColor(0xE5E5EA).CGColor;
    field.attributedPlaceholder = [[NSAttributedString alloc] initWithString:placeholder
                                                                 attributes:@{NSForegroundColorAttributeName: ldColor(0xC7C7CC)}];
    field.autocorrectionType = UITextAutocorrectionTypeNo;
    field.autocapitalizationType = UITextAutocapitalizationTypeNone;
    field.clearButtonMode = UITextFieldViewModeWhileEditing;
    field.leftView = [[UIView alloc] initWithFrame:CGRectMake(0, 0, 12, 1)];
    field.leftViewMode = UITextFieldViewModeAlways;
    field.translatesAutoresizingMaskIntoConstraints = NO;
    field.delegate = self;
    return field;
}

- (void)buildUI {
    self.scrollView = [[UIScrollView alloc] init];
    self.scrollView.translatesAutoresizingMaskIntoConstraints = NO;
    self.scrollView.keyboardDismissMode = UIScrollViewKeyboardDismissModeOnDrag;
    self.scrollView.alwaysBounceVertical = YES;
    [self.view addSubview:self.scrollView];
    [NSLayoutConstraint activateConstraints:@[
        [self.scrollView.topAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.topAnchor],
        [self.scrollView.leadingAnchor constraintEqualToAnchor:self.view.leadingAnchor],
        [self.scrollView.trailingAnchor constraintEqualToAnchor:self.view.trailingAnchor],
        [self.scrollView.bottomAnchor constraintEqualToAnchor:self.view.bottomAnchor],
    ]];

    self.stackView = [[UIStackView alloc] init];
    self.stackView.axis = UILayoutConstraintAxisVertical;
    self.stackView.spacing = 14.0;
    self.stackView.translatesAutoresizingMaskIntoConstraints = NO;
    [self.scrollView addSubview:self.stackView];
    [NSLayoutConstraint activateConstraints:@[
        [self.stackView.topAnchor constraintEqualToAnchor:self.scrollView.contentLayoutGuide.topAnchor constant:12.0],
        [self.stackView.leadingAnchor constraintEqualToAnchor:self.scrollView.contentLayoutGuide.leadingAnchor constant:18.0],
        [self.stackView.trailingAnchor constraintEqualToAnchor:self.scrollView.contentLayoutGuide.trailingAnchor constant:-18.0],
        [self.stackView.bottomAnchor constraintEqualToAnchor:self.scrollView.contentLayoutGuide.bottomAnchor constant:-24.0],
        [self.stackView.widthAnchor constraintEqualToAnchor:self.scrollView.frameLayoutGuide.widthAnchor constant:-36.0],
    ]];

    LDGradientView *hero = [[LDGradientView alloc] init];
    hero.layer.cornerRadius = 24.0;
    hero.layer.masksToBounds = YES;
    hero.translatesAutoresizingMaskIntoConstraints = NO;
    [self.stackView addArrangedSubview:hero];

    UIStackView *heroStack = [[UIStackView alloc] init];
    heroStack.axis = UILayoutConstraintAxisVertical;
    heroStack.spacing = 4.0;
    heroStack.translatesAutoresizingMaskIntoConstraints = NO;
    [hero addSubview:heroStack];
    [NSLayoutConstraint activateConstraints:@[
        [heroStack.topAnchor constraintEqualToAnchor:hero.topAnchor constant:20.0],
        [heroStack.leadingAnchor constraintEqualToAnchor:hero.leadingAnchor constant:20.0],
        [heroStack.trailingAnchor constraintEqualToAnchor:hero.trailingAnchor constant:-20.0],
        [heroStack.bottomAnchor constraintEqualToAnchor:hero.bottomAnchor constant:-20.0],
    ]];

    UILabel *title = [self labelWithText:@"蓝桌" size:34 weight:UIFontWeightHeavy color:[UIColor whiteColor]];
    [heroStack addArrangedSubview:title];
    UILabel *subtitle = [self labelWithText:@"远程桌面 · 苹果手机控制端" size:15 weight:UIFontWeightSemibold color:[UIColor colorWithWhite:1.0 alpha:0.96]];
    [heroStack addArrangedSubview:subtitle];
    UILabel *note = [self labelWithText:@"仅作为控制端，不能被其他设备控制 · 支持控制 / 仅观看" size:12 weight:UIFontWeightRegular color:[UIColor colorWithWhite:1.0 alpha:0.82]];
    [heroStack addArrangedSubview:note];
    UILabel *version = [self labelWithText:@"v2.1.3 · 控制端" size:11 weight:UIFontWeightSemibold color:[UIColor colorWithWhite:1.0 alpha:0.72]];
    [heroStack addArrangedSubview:version];

    self.statusLabel = [self labelWithText:@"未连接" size:14 weight:UIFontWeightSemibold color:ldColor(0x8E8E93)];
    self.statusLabel.textAlignment = NSTextAlignmentCenter;
    self.statusLabel.backgroundColor = [UIColor whiteColor];
    self.statusLabel.layer.cornerRadius = 14.0;
    self.statusLabel.layer.masksToBounds = YES;
    self.statusLabel.layer.borderWidth = 1.0;
    self.statusLabel.layer.borderColor = ldColor(0xE5E5EA).CGColor;
    [self.statusLabel.heightAnchor constraintEqualToConstant:42.0].active = YES;
    [self.stackView addArrangedSubview:self.statusLabel];

    UIStackView *hostsHeader = [[UIStackView alloc] init];
    hostsHeader.axis = UILayoutConstraintAxisHorizontal;
    hostsHeader.alignment = UIStackViewAlignmentCenter;
    hostsHeader.spacing = 8.0;
    UILabel *hostsTitle = [self labelWithText:@"发现的电脑" size:18 weight:UIFontWeightBold color:ldColor(0x1C1C1E)];
    [hostsHeader addArrangedSubview:hostsTitle];
    UIView *spacer = [[UIView alloc] init];
    [spacer setContentHuggingPriority:UILayoutPriorityDefaultLow forAxis:UILayoutConstraintAxisHorizontal];
    [hostsHeader addArrangedSubview:spacer];
    self.refreshButton = [self buttonWithTitle:@"刷新" background:ldColor(0xE5E5EA) color:ldColor(0x1C1C1E)];
    self.refreshButton.titleLabel.font = [UIFont systemFontOfSize:13 weight:UIFontWeightSemibold];
    self.refreshButton.layer.cornerRadius = 17.0;
    [self.refreshButton.widthAnchor constraintEqualToConstant:68.0].active = YES;
    [self.refreshButton.heightAnchor constraintEqualToConstant:34.0].active = YES;
    [self.refreshButton addTarget:self action:@selector(refreshTapped) forControlEvents:UIControlEventTouchUpInside];
    [hostsHeader addArrangedSubview:self.refreshButton];
    [self.stackView addArrangedSubview:hostsHeader];

    self.hostsStack = [[UIStackView alloc] init];
    self.hostsStack.axis = UILayoutConstraintAxisVertical;
    self.hostsStack.spacing = 10.0;
    [self.stackView addArrangedSubview:self.hostsStack];
    self.discoveryStatusLabel = [self labelWithText:@"正在搜索局域网内的电脑…" size:12 weight:UIFontWeightRegular color:ldColor(0x8E8E93)];
    [self.stackView addArrangedSubview:self.discoveryStatusLabel];

    UIView *card = [self cardView];
    [self.stackView addArrangedSubview:card];
    UIStackView *form = [[UIStackView alloc] init];
    form.axis = UILayoutConstraintAxisVertical;
    form.spacing = 12.0;
    form.translatesAutoresizingMaskIntoConstraints = NO;
    [card addSubview:form];
    [NSLayoutConstraint activateConstraints:@[
        [form.topAnchor constraintEqualToAnchor:card.topAnchor constant:18.0],
        [form.leadingAnchor constraintEqualToAnchor:card.leadingAnchor constant:18.0],
        [form.trailingAnchor constraintEqualToAnchor:card.trailingAnchor constant:-18.0],
        [form.bottomAnchor constraintEqualToAnchor:card.bottomAnchor constant:-18.0],
    ]];

    UILabel *manualTitle = [self labelWithText:@"手动连接" size:18 weight:UIFontWeightBold color:ldColor(0x1C1C1E)];
    [form addArrangedSubview:manualTitle];

    [form addArrangedSubview:[self rowWithLabel:@"网络地址" field:({
        self.ipField = [self fieldWithPlaceholder:@"例如 192.168.1.20"];
        self.ipField.keyboardType = UIKeyboardTypeNumbersAndPunctuation;
        self.ipField.returnKeyType = UIReturnKeyNext;
        self.ipField;
    })]];
    [form addArrangedSubview:[self rowWithLabel:@"端口" field:({
        self.portField = [self fieldWithPlaceholder:@"8765"];
        self.portField.keyboardType = UIKeyboardTypeNumberPad;
        self.portField.text = @"8765";
        self.portField;
    })]];

    UIStackView *fpsRow = [[UIStackView alloc] init];
    fpsRow.axis = UILayoutConstraintAxisHorizontal;
    fpsRow.alignment = UIStackViewAlignmentCenter;
    fpsRow.spacing = 10.0;
    UILabel *fpsLabel = [self labelWithText:@"刷新率" size:13 weight:UIFontWeightRegular color:ldColor(0x8E8E93)];
    [fpsLabel.widthAnchor constraintEqualToConstant:72.0].active = YES;
    [fpsRow addArrangedSubview:fpsLabel];
    self.fpsButton = [UIButton buttonWithType:UIButtonTypeCustom];
    self.fpsButton.backgroundColor = ldColor(0xF2F2F7);
    self.fpsButton.layer.cornerRadius = 12.0;
    self.fpsButton.layer.borderWidth = 1.0;
    self.fpsButton.layer.borderColor = ldColor(0xE5E5EA).CGColor;
    [self.fpsButton setTitleColor:ldColor(0x1C1C1E) forState:UIControlStateNormal];
    self.fpsButton.titleLabel.font = [UIFont systemFontOfSize:15 weight:UIFontWeightMedium];
    self.fpsButton.contentHorizontalAlignment = UIControlContentHorizontalAlignmentLeft;
    self.fpsButton.contentEdgeInsets = UIEdgeInsetsMake(0, 12.0, 0, 12.0);
    [self.fpsButton.heightAnchor constraintEqualToConstant:42.0].active = YES;
    [self.fpsButton addTarget:self action:@selector(showFpsPicker) forControlEvents:UIControlEventTouchUpInside];
    [self.fpsButton setContentHuggingPriority:UILayoutPriorityDefaultLow forAxis:UILayoutConstraintAxisHorizontal];
    [fpsRow addArrangedSubview:self.fpsButton];
    [form addArrangedSubview:fpsRow];

    UILabel *fpsNote = [self labelWithText:@"刷新率由控制端选择，默认 120 FPS；带宽不足时自动降低码率并跳帧，分辨率不变。" size:12 weight:UIFontWeightRegular color:ldColor(0x8E8E93)];
    [form addArrangedSubview:fpsNote];
    UILabel *noPasswordLabel = [self labelWithText:@"无需密码：输入网络地址和端口即可直接连接；被控端开启 TLS 加密时手机端会自动尝试加密连接。" size:12 weight:UIFontWeightRegular color:ldColor(0x8E8E93)];
    [form addArrangedSubview:noPasswordLabel];

    UILabel *modeLabel = [self labelWithText:@"连接模式" size:12 weight:UIFontWeightRegular color:ldColor(0x8E8E93)];
    [form addArrangedSubview:modeLabel];
    self.modeControl = [[UISegmentedControl alloc] initWithItems:@[@"控制模式", @"仅观看模式"]];
    self.modeControl.selectedSegmentIndex = 0;
    self.modeControl.backgroundColor = ldColor(0xE5E5EA);
    self.modeControl.selectedSegmentTintColor = [UIColor whiteColor];
    self.modeControl.layer.cornerRadius = 10.0;
    self.modeControl.layer.masksToBounds = YES;
    [self.modeControl setTitleTextAttributes:@{
        NSForegroundColorAttributeName: ldColor(0x1C1C1E),
        NSFontAttributeName: [UIFont systemFontOfSize:14 weight:UIFontWeightRegular],
    } forState:UIControlStateNormal];
    [self.modeControl setTitleTextAttributes:@{
        NSForegroundColorAttributeName: ldColor(0x1C1C1E),
        NSFontAttributeName: [UIFont systemFontOfSize:14 weight:UIFontWeightSemibold],
    } forState:UIControlStateSelected];
    [self.modeControl addTarget:self action:@selector(modeChanged) forControlEvents:UIControlEventValueChanged];
    [self.modeControl.heightAnchor constraintEqualToConstant:38.0].active = YES;
    [form addArrangedSubview:self.modeControl];
    self.modeDescLabel = [self labelWithText:@"" size:12 weight:UIFontWeightRegular color:ldColor(0x8E8E93)];
    [form addArrangedSubview:self.modeDescLabel];

    self.connectButton = [self buttonWithTitle:@"连接" background:ldColor(0x0A84FF) color:[UIColor whiteColor]];
    self.connectButton.titleLabel.font = [UIFont systemFontOfSize:17 weight:UIFontWeightBold];
    self.connectButton.layer.cornerRadius = 14.0;
    [self.connectButton.heightAnchor constraintEqualToConstant:50.0].active = YES;
    [self.connectButton addTarget:self action:@selector(connectTapped) forControlEvents:UIControlEventTouchUpInside];
    [form addArrangedSubview:self.connectButton];

    UILabel *footer = [self labelWithText:@"苹果手机端只包含控制端功能，不监听端口，也没有被控服务。" size:12 weight:UIFontWeightRegular color:ldColor(0x8E8E93)];
    [self.stackView addArrangedSubview:footer];

    UITapGestureRecognizer *tap = [[UITapGestureRecognizer alloc] initWithTarget:self action:@selector(dismissKeyboard)];
    tap.cancelsTouchesInView = NO;
    [self.scrollView addGestureRecognizer:tap];
}

- (UIView *)rowWithLabel:(NSString *)text field:(UITextField *)field {
    UIStackView *row = [[UIStackView alloc] init];
    row.axis = UILayoutConstraintAxisHorizontal;
    row.alignment = UIStackViewAlignmentCenter;
    row.spacing = 10.0;
    UILabel *label = [self labelWithText:text size:13 weight:UIFontWeightRegular color:ldColor(0x8E8E93)];
    [label.widthAnchor constraintEqualToConstant:72.0].active = YES;
    [row addArrangedSubview:label];
    [row addArrangedSubview:field];
    [field setContentHuggingPriority:UILayoutPriorityDefaultLow forAxis:UILayoutConstraintAxisHorizontal];
    [field.heightAnchor constraintEqualToConstant:42.0].active = YES;
    return row;
}

- (void)dismissKeyboard {
    [self.view endEditing:YES];
}

- (void)loadPrefs {
    NSUserDefaults *defaults = [NSUserDefaults standardUserDefaults];
    self.ipField.text = [defaults stringForKey:@"last_ip"] ?: @"";
    NSInteger port = [defaults integerForKey:@"last_port"];
    self.portField.text = port > 0 ? [NSString stringWithFormat:@"%ld", (long)port] : @"8765";
    NSString *mode = [defaults stringForKey:@"last_mode"] ?: @"control";
    self.modeControl.selectedSegmentIndex = [mode isEqualToString:@"view"] ? 1 : 0;
    self.selectedFps = [LanDeskSession normalizeFps:[defaults integerForKey:@"last_fps"]];
    [self updateFpsButtonTitle];
}

- (void)updateFpsButtonTitle {
    [self.fpsButton setTitle:[NSString stringWithFormat:@"%ld FPS", (long)self.selectedFps] forState:UIControlStateNormal];
}

- (void)showFpsPicker {
    UIAlertController *sheet = [UIAlertController alertControllerWithTitle:[NSString stringWithFormat:@"刷新率（当前 %ld FPS）", (long)self.selectedFps]
                                                                   message:@"由控制端选择，默认 120 FPS；带宽不足时自动降低码率并跳帧"
                                                            preferredStyle:UIAlertControllerStyleActionSheet];
    __weak typeof(self) weakSelf = self;
    for (NSNumber *number in [LanDeskSession fpsOptions]) {
        NSInteger fps = number.integerValue;
        NSString *title = [NSString stringWithFormat:@"%ld FPS%@", (long)fps, fps == self.selectedFps ? @" ✓" : @""];
        [sheet addAction:[UIAlertAction actionWithTitle:title style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
            typeof(self) strongSelf = weakSelf;
            if (strongSelf == nil) {
                return;
            }
            strongSelf.selectedFps = fps;
            [strongSelf updateFpsButtonTitle];
            [strongSelf savePrefs];
        }]];
    }
    [sheet addAction:[UIAlertAction actionWithTitle:@"取消" style:UIAlertActionStyleCancel handler:nil]];
    if (sheet.popoverPresentationController != nil) {
        sheet.popoverPresentationController.sourceView = self.fpsButton;
        sheet.popoverPresentationController.sourceRect = self.fpsButton.bounds;
    }
    [self presentViewController:sheet animated:YES completion:nil];
}

- (void)savePrefs {
    NSUserDefaults *defaults = [NSUserDefaults standardUserDefaults];
    [defaults setObject:self.ipField.text ?: @"" forKey:@"last_ip"];
    [defaults setInteger:self.portField.text.integerValue forKey:@"last_port"];
    [defaults setObject:self.modeControl.selectedSegmentIndex == 1 ? @"view" : @"control" forKey:@"last_mode"];
    [defaults setInteger:self.selectedFps forKey:@"last_fps"];
    [defaults synchronize];
}

- (void)updateModeDescription {
    if (self.modeControl.selectedSegmentIndex == 1) {
        self.modeDescLabel.text = @"只接收电脑画面和剪贴板，不向电脑发送任何鼠标、键盘、文件或剪贴板操作。";
    } else {
        self.modeDescLabel.text = @"可操作电脑的鼠标键盘、发送文件，剪贴板自动双向同步；若已有其他控制端，会自动降为仅观看。";
    }
}

- (void)modeChanged {
    [self updateModeDescription];
    [self savePrefs];
}

- (void)startDiscovery {
    if (self.discovering) {
        return;
    }
    self.discovering = YES;
    self.discoveryStatusLabel.text = @"正在搜索局域网内的电脑…";
    self.discoveryStatusLabel.textColor = ldColor(0x0A84FF);
    __weak typeof(self) weakSelf = self;
    [LDDiscovery discoverWithCompletion:^(NSArray<NSDictionary *> *hosts) {
        typeof(self) strongSelf = weakSelf;
        if (strongSelf == nil) {
            return;
        }
        strongSelf.discovering = NO;
        strongSelf.discoveredHosts = hosts;
        [strongSelf updateHosts:hosts];
        if (hosts.count > 0) {
            strongSelf.discoveryStatusLabel.text = [NSString stringWithFormat:@"发现 %lu 台电脑，点击列表项自动填入地址。", (unsigned long)hosts.count];
            strongSelf.discoveryStatusLabel.textColor = ldColor(0x8E8E93);
        } else {
            strongSelf.discoveryStatusLabel.text = @"未发现电脑，可手动输入网络地址或点击刷新。";
            strongSelf.discoveryStatusLabel.textColor = ldColor(0x8E8E93);
        }
    }];
}

- (void)updateHosts:(NSArray<NSDictionary *> *)hosts {
    for (UIView *view in self.hostsStack.arrangedSubviews) {
        [self.hostsStack removeArrangedSubview:view];
        [view removeFromSuperview];
    }
    if (hosts.count == 0) {
        UILabel *empty = [self labelWithText:@"暂未发现电脑" size:13 weight:UIFontWeightRegular color:ldColor(0x8E8E93)];
        [self.hostsStack addArrangedSubview:empty];
        return;
    }
    for (NSInteger i = 0; i < (NSInteger)hosts.count; i++) {
        NSDictionary *host = hosts[i];
        UIButton *button = [UIButton buttonWithType:UIButtonTypeCustom];
        button.backgroundColor = [UIColor whiteColor];
        button.layer.cornerRadius = 16.0;
        button.layer.borderWidth = 1.0;
        button.layer.borderColor = ldColor(0xE5E5EA).CGColor;
        button.layer.shadowColor = [UIColor blackColor].CGColor;
        button.layer.shadowOpacity = 0.05;
        button.layer.shadowRadius = 10.0;
        button.layer.shadowOffset = CGSizeMake(0.0, 3.0);
        button.contentHorizontalAlignment = UIControlContentHorizontalAlignmentLeft;
        button.titleLabel.numberOfLines = 0;
        button.contentEdgeInsets = UIEdgeInsetsMake(14.0, 16.0, 14.0, 16.0);
        button.tag = i;
        BOOL allow = [host[@"allow_control"] boolValue];
        NSInteger sw = [host[@"screen_w"] integerValue];
        NSInteger sh = [host[@"screen_h"] integerValue];
        NSString *screen = (sw > 0 && sh > 0) ? [NSString stringWithFormat:@" · %ld×%ld", (long)sw, (long)sh] : @"";
        NSString *subtitle = [NSString stringWithFormat:@"%@:%@ · %@%@", host[@"ip"], host[@"port"], allow ? @"可控制" : @"仅观看", screen];
        NSMutableAttributedString *title = [[NSMutableAttributedString alloc] initWithString:@"● "
                                                                                 attributes:@{
                                                                                     NSFontAttributeName: [UIFont systemFontOfSize:10 weight:UIFontWeightBold],
                                                                                     NSForegroundColorAttributeName: ldColor(0x34C759),
                                                                                 }];
        [title appendAttributedString:[[NSAttributedString alloc] initWithString:[NSString stringWithFormat:@"%@\n", host[@"name"]]
                                                                      attributes:@{
                                                                          NSFontAttributeName: [UIFont systemFontOfSize:16 weight:UIFontWeightSemibold],
                                                                          NSForegroundColorAttributeName: ldColor(0x1C1C1E),
                                                                      }]];
        [title appendAttributedString:[[NSAttributedString alloc] initWithString:subtitle
                                                                      attributes:@{
                                                                          NSFontAttributeName: [UIFont systemFontOfSize:12 weight:UIFontWeightRegular],
                                                                          NSForegroundColorAttributeName: ldColor(0x8E8E93),
                                                                      }]];
        [title appendAttributedString:[[NSAttributedString alloc] initWithString:@"  ›"
                                                                      attributes:@{
                                                                          NSFontAttributeName: [UIFont systemFontOfSize:15 weight:UIFontWeightSemibold],
                                                                          NSForegroundColorAttributeName: ldColor(0x0A84FF),
                                                                      }]];
        [button setAttributedTitle:title forState:UIControlStateNormal];
        [button addTarget:self action:@selector(hostTapped:) forControlEvents:UIControlEventTouchUpInside];
        [self.hostsStack addArrangedSubview:button];
    }
}

- (void)hostTapped:(UIButton *)sender {
    NSInteger index = sender.tag;
    if (index < 0 || index >= (NSInteger)self.discoveredHosts.count) {
        return;
    }
    NSDictionary *host = self.discoveredHosts[index];
    self.ipField.text = host[@"ip"];
    self.portField.text = [NSString stringWithFormat:@"%@", host[@"port"]];
    [self setStatus:[NSString stringWithFormat:@"已选择 %@，点击连接即可。", host[@"name"]] color:ldColor(0x0A84FF)];
    [self.view endEditing:YES];
}

- (void)refreshTapped {
    [self startDiscovery];
}

- (void)setStatus:(NSString *)text color:(UIColor *)color {
    self.statusLabel.text = text;
    self.statusLabel.textColor = color;
}

- (void)setConnectingUI:(BOOL)connecting {
    self.connectButton.enabled = !connecting;
    [self.connectButton setTitle:connecting ? @"正在连接…" : @"连接" forState:UIControlStateNormal];
    self.connectButton.alpha = connecting ? 0.65 : 1.0;
    self.ipField.enabled = !connecting;
    self.portField.enabled = !connecting;
    self.fpsButton.enabled = !connecting;
    self.fpsButton.alpha = connecting ? 0.65 : 1.0;
    self.modeControl.enabled = !connecting;
    self.refreshButton.enabled = !connecting;
    self.refreshButton.alpha = connecting ? 0.65 : 1.0;
}

- (void)connectTapped {
    LDSessionState state = [LanDeskSession sharedSession].state;
    if (self.launchingViewer || state == LDSessionStateConnecting || state == LDSessionStateAuthenticating || state == LDSessionStateConnected) {
        return;
    }
    NSString *ip = [self.ipField.text stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
    if (ip.length > 1 && [ip hasPrefix:@"["] && [ip hasSuffix:@"]"]) {
        ip = [[ip substringWithRange:NSMakeRange(1, ip.length - 2)] stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
    }
    NSString *portText = [self.portField.text stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
    if (ip.length == 0) {
        [self setStatus:@"请输入电脑的网络地址，或从上方列表选择发现的电脑。" color:ldColor(0xFF3B30)];
        [self.ipField becomeFirstResponder];
        return;
    }
    NSInteger port = portText.integerValue;
    if (port < 1 || port > 65535) {
        [self setStatus:@"端口必须是 1-65535 的数字。" color:ldColor(0xFF3B30)];
        [self.portField becomeFirstResponder];
        return;
    }
    if ([ip containsString:@":"]) {
        UIAlertController *alert = [UIAlertController alertControllerWithTitle:@"公网连接安全提醒"
                                                                       message:@"你正在使用公网 IPv6 地址连接。手机端会自动尝试 TLS 加密连接（自签证书，不校验证书指纹）；如果被控端未开启 TLS 加密，画面、键盘和文件可能被网络中的其他人截获。\n\n建议在电脑端开启 TLS 加密后再连接。\n\n仍要继续连接吗？"
                                                                preferredStyle:UIAlertControllerStyleAlert];
        [alert addAction:[UIAlertAction actionWithTitle:@"取消" style:UIAlertActionStyleCancel handler:nil]];
        [alert addAction:[UIAlertAction actionWithTitle:@"继续连接" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
            [self startConnectWithIP:ip port:port];
        }]];
        [self presentViewController:alert animated:YES completion:nil];
        return;
    }
    [self startConnectWithIP:ip port:port];
}

- (void)startConnectWithIP:(NSString *)ip port:(NSInteger)port {
    [self.view endEditing:YES];
    [self savePrefs];
    [self setConnectingUI:YES];
    NSString *display = [ip containsString:@":"] ? [NSString stringWithFormat:@"[%@]:%ld", ip, (long)port] : [NSString stringWithFormat:@"%@:%ld", ip, (long)port];
    [self setStatus:[NSString stringWithFormat:@"正在连接 %@…", display] color:ldColor(0x0A84FF)];
    NSString *name = [UIDevice currentDevice].name;
    if (name.length == 0) {
        name = @"苹果手机";
    }
    if (name.length > 40) {
        name = [name substringToIndex:40];
    }
    NSString *mode = self.modeControl.selectedSegmentIndex == 1 ? @"view" : @"control";
    [LanDeskSession sharedSession].delegate = self;
    [[LanDeskSession sharedSession] connectHost:ip port:port mode:mode name:name fps:self.selectedFps];
}

- (BOOL)textFieldShouldReturn:(UITextField *)textField {
    if (textField == self.ipField) {
        [self.portField becomeFirstResponder];
    } else if (textField == self.portField) {
        [textField resignFirstResponder];
        [self connectTapped];
    } else {
        [textField resignFirstResponder];
    }
    return YES;
}

#pragma mark - LDSessionDelegate

- (void)session:(LanDeskSession *)session didChangeState:(LDSessionState)state message:(NSString *)message {
    switch (state) {
        case LDSessionStateConnecting:
            [self setConnectingUI:YES];
            [self setStatus:message.length > 0 ? message : @"正在连接…" color:ldColor(0x0A84FF)];
            break;
        case LDSessionStateAuthenticating:
            [self setConnectingUI:YES];
            [self setStatus:@"正在连接…" color:ldColor(0x0A84FF)];
            break;
        case LDSessionStateConnected:
            [self setStatus:@"已连接，正在打开画面…" color:ldColor(0x34C759)];
            break;
        case LDSessionStateError:
            self.launchingViewer = NO;
            [self setConnectingUI:NO];
            [self setStatus:[NSString stringWithFormat:@"连接失败：%@", message.length > 0 ? message : @"未知错误"] color:ldColor(0xFF3B30)];
            break;
        case LDSessionStateDisconnected:
            if (!self.launchingViewer) {
                [self setConnectingUI:NO];
                [self setStatus:message.length > 0 ? message : @"已断开连接。" color:ldColor(0x8E8E93)];
            }
            break;
        default:
            break;
    }
}

- (void)session:(LanDeskSession *)session didAuthenticate:(LDHelloInfo *)info {
    if (self.launchingViewer) {
        return;
    }
    self.launchingViewer = YES;
    [self setStatus:@"已连接，正在打开画面…" color:ldColor(0x34C759)];
    ViewerViewController *viewer = [[ViewerViewController alloc] init];
    [self.navigationController pushViewController:viewer animated:YES];
}

- (void)session:(LanDeskSession *)session didReceiveFrame:(UIImage *)image seq:(uint32_t)seq {
}

- (void)session:(LanDeskSession *)session didUpdateStats:(CGFloat)fps kbps:(CGFloat)kbps {
}

- (void)session:(LanDeskSession *)session didReceiveClipboard:(NSString *)text {
}

- (void)session:(LanDeskSession *)session didReceiveToast:(NSString *)text {
}

- (void)session:(LanDeskSession *)session didChangeMode:(NSString *)mode reason:(NSString *)reason {
}

- (void)session:(LanDeskSession *)session fileStarted:(NSString *)name size:(int64_t)size index:(NSInteger)index total:(NSInteger)total {
}

- (void)session:(LanDeskSession *)session fileProgress:(NSString *)name sent:(int64_t)sent total:(int64_t)total index:(NSInteger)index totalFiles:(NSInteger)totalFiles {
}

- (void)session:(LanDeskSession *)session fileDone:(NSString *)name index:(NSInteger)index total:(NSInteger)total {
}

- (void)session:(LanDeskSession *)session fileError:(NSString *)name message:(NSString *)message {
}

- (void)session:(LanDeskSession *)session fileBatchDone:(NSInteger)count totalSize:(int64_t)totalSize {
}

@end
