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

@interface HomeViewController () <LDSessionDelegate, UITextFieldDelegate>
@property(nonatomic, strong) UIScrollView *scrollView;
@property(nonatomic, strong) UIStackView *stackView;
@property(nonatomic, strong) UIStackView *devicesPage;
@property(nonatomic, strong) UIStackView *assistPage;
@property(nonatomic, strong) UIStackView *mePage;
@property(nonatomic, strong) UIView *tabBar;
@property(nonatomic, strong) NSArray<UIImageView *> *tabIcons;
@property(nonatomic, strong) NSArray<UILabel *> *tabLabels;
@property(nonatomic, assign) NSInteger activeTab;

@property(nonatomic, strong) UILabel *statusLabel;
@property(nonatomic, strong) UIStackView *hostsStack;
@property(nonatomic, strong) UIStackView *offlineStack;
@property(nonatomic, strong) UILabel *discoveryStatusLabel;
@property(nonatomic, strong) UIButton *onlineHeaderButton;
@property(nonatomic, strong) UIButton *offlineHeaderButton;
@property(nonatomic, strong) UIButton *allDevicesButton;
@property(nonatomic, strong) UITextField *ipField;
@property(nonatomic, strong) UITextField *portField;
@property(nonatomic, strong) UIButton *fpsButton;
@property(nonatomic, strong) UILabel *meFpsLabel;
@property(nonatomic, assign) NSInteger selectedFps;
@property(nonatomic, strong) UISegmentedControl *modeControl;
@property(nonatomic, strong) UILabel *modeDescLabel;
@property(nonatomic, strong) UIButton *connectButton;
@property(nonatomic, strong) UIButton *refreshButton;
@property(nonatomic, strong) NSArray<NSDictionary *> *discoveredHosts;
@property(nonatomic, strong) NSArray<NSDictionary *> *knownHosts;
@property(nonatomic, strong) NSArray<NSDictionary *> *offlineDevices;
@property(nonatomic, assign) BOOL discovering;
@property(nonatomic, assign) BOOL launchingViewer;
@property(nonatomic, assign) BOOL showAllDevices;
@property(nonatomic, assign) BOOL onlineCollapsed;
@property(nonatomic, assign) BOOL offlineCollapsed;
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
    self.knownHosts = @[];
    self.offlineDevices = @[];
    self.selectedFps = [LanDeskSession defaultFps];
    self.showAllDevices = YES;
    self.onlineCollapsed = NO;
    self.offlineCollapsed = NO;
    self.activeTab = 0;
    [self loadKnownHosts];
    [self buildUI];
    [self loadPrefs];
    [self updateModeDescription];
    [self selectTab:0];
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

#pragma mark - UI helpers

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

- (UIButton *)pillButtonWithTitle:(NSString *)title image:(NSString *)imageName {
    UIButton *button = [UIButton buttonWithType:UIButtonTypeCustom];
    [button setTitle:title forState:UIControlStateNormal];
    [button setTitleColor:ldColor(0x1C1C1E) forState:UIControlStateNormal];
    button.titleLabel.font = [UIFont systemFontOfSize:13 weight:UIFontWeightSemibold];
    button.backgroundColor = ldColor(0xE9EBEF);
    button.layer.cornerRadius = 17.0;
    button.contentEdgeInsets = UIEdgeInsetsMake(0, 12.0, 0, 12.0);
    button.imageEdgeInsets = UIEdgeInsetsMake(0, -4.0, 0, 4.0);
    UIImage *image = [UIImage systemImageNamed:imageName];
    if (image != nil) {
        [button setImage:image forState:UIControlStateNormal];
        button.tintColor = ldColor(0x1C1C1E);
    }
    button.translatesAutoresizingMaskIntoConstraints = NO;
    [button.heightAnchor constraintEqualToConstant:34.0].active = YES;
    return button;
}

- (UIButton *)sectionHeaderButtonWithTitle:(NSString *)title action:(SEL)action {
    UIButton *button = [UIButton buttonWithType:UIButtonTypeCustom];
    [button setTitle:title forState:UIControlStateNormal];
    [button setTitleColor:ldColor(0x6E6E73) forState:UIControlStateNormal];
    button.titleLabel.font = [UIFont systemFontOfSize:15 weight:UIFontWeightSemibold];
    button.contentHorizontalAlignment = UIControlContentHorizontalAlignmentLeft;
    button.translatesAutoresizingMaskIntoConstraints = NO;
    [button.heightAnchor constraintEqualToConstant:30.0].active = YES;
    [button addTarget:self action:action forControlEvents:UIControlEventTouchUpInside];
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

- (UIStackView *)pageStack {
    UIStackView *stack = [[UIStackView alloc] init];
    stack.axis = UILayoutConstraintAxisVertical;
    stack.spacing = 14.0;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    return stack;
}

#pragma mark - Build UI

- (void)buildUI {
    self.tabBar = [[UIView alloc] init];
    self.tabBar.backgroundColor = [UIColor whiteColor];
    self.tabBar.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:self.tabBar];
    UIView *tabLine = [[UIView alloc] init];
    tabLine.backgroundColor = ldColor(0xE5E5EA);
    tabLine.translatesAutoresizingMaskIntoConstraints = NO;
    [self.tabBar addSubview:tabLine];
    [NSLayoutConstraint activateConstraints:@[
        [self.tabBar.leadingAnchor constraintEqualToAnchor:self.view.leadingAnchor],
        [self.tabBar.trailingAnchor constraintEqualToAnchor:self.view.trailingAnchor],
        [self.tabBar.bottomAnchor constraintEqualToAnchor:self.view.bottomAnchor],
        [self.tabBar.topAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.bottomAnchor constant:-64.0],
        [tabLine.topAnchor constraintEqualToAnchor:self.tabBar.topAnchor],
        [tabLine.leadingAnchor constraintEqualToAnchor:self.tabBar.leadingAnchor],
        [tabLine.trailingAnchor constraintEqualToAnchor:self.tabBar.trailingAnchor],
        [tabLine.heightAnchor constraintEqualToConstant:1.0],
    ]];

    self.scrollView = [[UIScrollView alloc] init];
    self.scrollView.translatesAutoresizingMaskIntoConstraints = NO;
    self.scrollView.keyboardDismissMode = UIScrollViewKeyboardDismissModeOnDrag;
    self.scrollView.alwaysBounceVertical = YES;
    [self.view addSubview:self.scrollView];
    [NSLayoutConstraint activateConstraints:@[
        [self.scrollView.topAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.topAnchor],
        [self.scrollView.leadingAnchor constraintEqualToAnchor:self.view.leadingAnchor],
        [self.scrollView.trailingAnchor constraintEqualToAnchor:self.view.trailingAnchor],
        [self.scrollView.bottomAnchor constraintEqualToAnchor:self.tabBar.topAnchor],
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

    self.devicesPage = [self pageStack];
    self.assistPage = [self pageStack];
    self.mePage = [self pageStack];
    [self.stackView addArrangedSubview:self.devicesPage];
    [self.stackView addArrangedSubview:self.assistPage];
    [self.stackView addArrangedSubview:self.mePage];
    [self buildDevicesPage];
    [self buildAssistPage];
    [self buildMePage];
    [self buildTabBar];

    UITapGestureRecognizer *tap = [[UITapGestureRecognizer alloc] initWithTarget:self action:@selector(dismissKeyboard)];
    tap.cancelsTouchesInView = NO;
    [self.scrollView addGestureRecognizer:tap];
}

- (void)buildDevicesPage {
    UIStackView *header = [[UIStackView alloc] init];
    header.axis = UILayoutConstraintAxisHorizontal;
    header.alignment = UIStackViewAlignmentCenter;
    header.spacing = 8.0;
    UILabel *title = [self labelWithText:@"可控设备" size:28 weight:UIFontWeightHeavy color:ldColor(0x1C1C1E)];
    [header addArrangedSubview:title];
    UIView *spacer = [[UIView alloc] init];
    [spacer setContentHuggingPriority:UILayoutPriorityDefaultLow forAxis:UILayoutConstraintAxisHorizontal];
    [header addArrangedSubview:spacer];
    self.allDevicesButton = [self pillButtonWithTitle:@"全部设备" image:@"rectangle.stack"];
    [self.allDevicesButton addTarget:self action:@selector(toggleAllDevices) forControlEvents:UIControlEventTouchUpInside];
    [header addArrangedSubview:self.allDevicesButton];
    [self.devicesPage addArrangedSubview:header];

    self.onlineHeaderButton = [self sectionHeaderButtonWithTitle:@"在线设备 0  ⌃" action:@selector(toggleOnlineSection)];
    [self.devicesPage addArrangedSubview:self.onlineHeaderButton];
    self.hostsStack = [[UIStackView alloc] init];
    self.hostsStack.axis = UILayoutConstraintAxisVertical;
    self.hostsStack.spacing = 10.0;
    [self.devicesPage addArrangedSubview:self.hostsStack];

    self.offlineHeaderButton = [self sectionHeaderButtonWithTitle:@"离线设备 0  ⌃" action:@selector(toggleOfflineSection)];
    [self.devicesPage addArrangedSubview:self.offlineHeaderButton];
    self.offlineStack = [[UIStackView alloc] init];
    self.offlineStack.axis = UILayoutConstraintAxisVertical;
    self.offlineStack.spacing = 10.0;
    [self.devicesPage addArrangedSubview:self.offlineStack];

    self.discoveryStatusLabel = [self labelWithText:@"正在搜索局域网内的电脑…" size:12 weight:UIFontWeightRegular color:ldColor(0x8E8E93)];
    [self.devicesPage addArrangedSubview:self.discoveryStatusLabel];
}

- (void)buildAssistPage {
    UILabel *title = [self labelWithText:@"远程协助" size:28 weight:UIFontWeightHeavy color:ldColor(0x1C1C1E)];
    [self.assistPage addArrangedSubview:title];
    UILabel *subtitle = [self labelWithText:@"输入电脑的 IP 地址和端口，或从“我的设备”选择设备。" size:13 weight:UIFontWeightRegular color:ldColor(0x8E8E93)];
    [self.assistPage addArrangedSubview:subtitle];

    UIView *card = [self cardView];
    [self.assistPage addArrangedSubview:card];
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

    UIStackView *topRow = [[UIStackView alloc] init];
    topRow.axis = UILayoutConstraintAxisHorizontal;
    topRow.alignment = UIStackViewAlignmentCenter;
    topRow.spacing = 8.0;
    UILabel *manualTitle = [self labelWithText:@"手动连接" size:18 weight:UIFontWeightBold color:ldColor(0x1C1C1E)];
    [topRow addArrangedSubview:manualTitle];
    UIView *spacer = [[UIView alloc] init];
    [spacer setContentHuggingPriority:UILayoutPriorityDefaultLow forAxis:UILayoutConstraintAxisHorizontal];
    [topRow addArrangedSubview:spacer];
    self.refreshButton = [self buttonWithTitle:@"刷新" background:ldColor(0xE9EBEF) color:ldColor(0x1C1C1E)];
    self.refreshButton.titleLabel.font = [UIFont systemFontOfSize:13 weight:UIFontWeightSemibold];
    self.refreshButton.layer.cornerRadius = 16.0;
    [self.refreshButton.widthAnchor constraintEqualToConstant:64.0].active = YES;
    [self.refreshButton.heightAnchor constraintEqualToConstant:32.0].active = YES;
    [self.refreshButton addTarget:self action:@selector(refreshTapped) forControlEvents:UIControlEventTouchUpInside];
    [topRow addArrangedSubview:self.refreshButton];
    [form addArrangedSubview:topRow];

    [form addArrangedSubview:[self rowWithLabel:@"网络地址" field:({
        self.ipField = [self fieldWithPlaceholder:@"例如 192.168.1.20 或 IPv6"];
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

    self.statusLabel = [self labelWithText:@"未连接" size:13 weight:UIFontWeightSemibold color:ldColor(0x8E8E93)];
    self.statusLabel.textAlignment = NSTextAlignmentCenter;
    [form addArrangedSubview:self.statusLabel];

    UILabel *footer = [self labelWithText:@"苹果手机端只包含控制端功能，不监听端口，也没有被控服务。" size:12 weight:UIFontWeightRegular color:ldColor(0x8E8E93)];
    [self.assistPage addArrangedSubview:footer];
}

- (void)buildMePage {
    UILabel *title = [self labelWithText:@"我的" size:28 weight:UIFontWeightHeavy color:ldColor(0x1C1C1E)];
    [self.mePage addArrangedSubview:title];

    UIView *card = [self cardView];
    [self.mePage addArrangedSubview:card];
    UIStackView *stack = [[UIStackView alloc] init];
    stack.axis = UILayoutConstraintAxisVertical;
    stack.spacing = 10.0;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    [card addSubview:stack];
    [NSLayoutConstraint activateConstraints:@[
        [stack.topAnchor constraintEqualToAnchor:card.topAnchor constant:18.0],
        [stack.leadingAnchor constraintEqualToAnchor:card.leadingAnchor constant:18.0],
        [stack.trailingAnchor constraintEqualToAnchor:card.trailingAnchor constant:-18.0],
        [stack.bottomAnchor constraintEqualToAnchor:card.bottomAnchor constant:-18.0],
    ]];
    [stack addArrangedSubview:[self labelWithText:@"蓝桌 LanDesk" size:20 weight:UIFontWeightBold color:ldColor(0x1C1C1E)]];
    [stack addArrangedSubview:[self labelWithText:@"v2.2.0 · 苹果手机控制端" size:13 weight:UIFontWeightRegular color:ldColor(0x8E8E93)]];
    [stack addArrangedSubview:[self labelWithText:@"仅作为控制端，不能被其他设备控制；支持控制 / 仅观看。" size:13 weight:UIFontWeightRegular color:ldColor(0x8E8E93)]];
    self.meFpsLabel = [self labelWithText:@"" size:13 weight:UIFontWeightMedium color:ldColor(0x1C1C1E)];
    [stack addArrangedSubview:self.meFpsLabel];
    UIButton *clearButton = [self buttonWithTitle:@"清除离线设备" background:ldColor(0xF2F2F7) color:ldColor(0xFF3B30)];
    clearButton.titleLabel.font = [UIFont systemFontOfSize:14 weight:UIFontWeightSemibold];
    [clearButton.heightAnchor constraintEqualToConstant:42.0].active = YES;
    [clearButton addTarget:self action:@selector(clearOfflineDevices) forControlEvents:UIControlEventTouchUpInside];
    [stack addArrangedSubview:clearButton];
}

- (void)buildTabBar {
    UIStackView *tabs = [[UIStackView alloc] init];
    tabs.axis = UILayoutConstraintAxisHorizontal;
    tabs.distribution = UIStackViewDistributionFillEqually;
    tabs.alignment = UIStackViewAlignmentFill;
    tabs.translatesAutoresizingMaskIntoConstraints = NO;
    [self.tabBar addSubview:tabs];
    [NSLayoutConstraint activateConstraints:@[
        [tabs.topAnchor constraintEqualToAnchor:self.tabBar.topAnchor constant:6.0],
        [tabs.leadingAnchor constraintEqualToAnchor:self.tabBar.leadingAnchor],
        [tabs.trailingAnchor constraintEqualToAnchor:self.tabBar.trailingAnchor],
        [tabs.bottomAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.bottomAnchor constant:-4.0],
    ]];
    NSArray<NSString *> *titles = @[@"我的设备", @"远程协助", @"我的"];
    NSArray<NSString *> *images = @[@"desktopcomputer", @"link", @"person.crop.circle"];
    NSMutableArray<UIImageView *> *icons = [NSMutableArray array];
    NSMutableArray<UILabel *> *labels = [NSMutableArray array];
    for (NSInteger i = 0; i < titles.count; i++) {
        UIView *item = [[UIView alloc] init];
        item.translatesAutoresizingMaskIntoConstraints = NO;
        UIImageView *icon = [[UIImageView alloc] init];
        UIImage *image = [UIImage systemImageNamed:images[i]];
        if (image == nil) {
            image = [UIImage systemImageNamed:@"circle"];
        }
        icon.image = image;
        icon.contentMode = UIViewContentModeScaleAspectFit;
        icon.translatesAutoresizingMaskIntoConstraints = NO;
        [item addSubview:icon];
        UILabel *label = [[UILabel alloc] init];
        label.text = titles[i];
        label.font = [UIFont systemFontOfSize:11 weight:UIFontWeightMedium];
        label.textAlignment = NSTextAlignmentCenter;
        label.translatesAutoresizingMaskIntoConstraints = NO;
        [item addSubview:label];
        UIButton *button = [UIButton buttonWithType:UIButtonTypeCustom];
        button.tag = i;
        button.translatesAutoresizingMaskIntoConstraints = NO;
        [button addTarget:self action:@selector(tabTapped:) forControlEvents:UIControlEventTouchUpInside];
        [item addSubview:button];
        [NSLayoutConstraint activateConstraints:@[
            [icon.topAnchor constraintEqualToAnchor:item.topAnchor constant:4.0],
            [icon.centerXAnchor constraintEqualToAnchor:item.centerXAnchor],
            [icon.widthAnchor constraintEqualToConstant:24.0],
            [icon.heightAnchor constraintEqualToConstant:24.0],
            [label.topAnchor constraintEqualToAnchor:icon.bottomAnchor constant:3.0],
            [label.leadingAnchor constraintEqualToAnchor:item.leadingAnchor constant:2.0],
            [label.trailingAnchor constraintEqualToAnchor:item.trailingAnchor constant:-2.0],
            [button.topAnchor constraintEqualToAnchor:item.topAnchor],
            [button.leadingAnchor constraintEqualToAnchor:item.leadingAnchor],
            [button.trailingAnchor constraintEqualToAnchor:item.trailingAnchor],
            [button.bottomAnchor constraintEqualToAnchor:item.bottomAnchor],
        ]];
        [tabs addArrangedSubview:item];
        [icons addObject:icon];
        [labels addObject:label];
    }
    self.tabIcons = icons;
    self.tabLabels = labels;
}

#pragma mark - Tabs

- (void)tabTapped:(UIButton *)sender {
    [self selectTab:sender.tag];
}

- (void)selectTab:(NSInteger)tab {
    self.activeTab = tab;
    self.devicesPage.hidden = tab != 0;
    self.assistPage.hidden = tab != 1;
    self.mePage.hidden = tab != 2;
    for (NSInteger i = 0; i < self.tabIcons.count; i++) {
        BOOL selected = i == tab;
        UIColor *color = selected ? ldColor(0x0A84FF) : ldColor(0x8E8E93);
        self.tabIcons[i].tintColor = color;
        self.tabLabels[i].textColor = color;
    }
    [self.scrollView setContentOffset:CGPointZero animated:NO];
}

- (void)toggleAllDevices {
    self.showAllDevices = !self.showAllDevices;
    [self.allDevicesButton setTitle:(self.showAllDevices ? @"全部设备" : @"仅在线") forState:UIControlStateNormal];
    [self rebuildDeviceLists];
}

- (void)toggleOnlineSection {
    self.onlineCollapsed = !self.onlineCollapsed;
    [self rebuildDeviceLists];
}

- (void)toggleOfflineSection {
    self.offlineCollapsed = !self.offlineCollapsed;
    [self rebuildDeviceLists];
}

#pragma mark - Device list

- (void)loadKnownHosts {
    NSArray *raw = [[NSUserDefaults standardUserDefaults] arrayForKey:@"known_hosts"];
    NSMutableArray<NSDictionary *> *list = [NSMutableArray array];
    if ([raw isKindOfClass:[NSArray class]]) {
        for (id item in raw) {
            if ([item isKindOfClass:[NSDictionary class]]) {
                [list addObject:item];
            }
        }
    }
    self.knownHosts = list;
}

- (void)saveKnownHosts {
    [[NSUserDefaults standardUserDefaults] setObject:self.knownHosts forKey:@"known_hosts"];
    [[NSUserDefaults standardUserDefaults] synchronize];
}

- (NSString *)platformForHost:(NSDictionary *)host {
    NSString *platform = host[@"platform"];
    if (platform.length > 0) {
        return platform;
    }
    NSString *name = [NSString stringWithFormat:@"%@", host[@"name"] ?: @""];
    if ([name containsString:@"Android"] || [name containsString:@"安卓"] || [name containsString:@"小米"] || [name containsString:@"手机"]) {
        return @"Android";
    }
    return @"Windows";
}

- (void)mergeKnownHosts:(NSArray<NSDictionary *> *)hosts {
    NSMutableArray<NSDictionary *> *merged = [NSMutableArray arrayWithArray:self.knownHosts];
    for (NSDictionary *host in hosts) {
        NSString *name = [NSString stringWithFormat:@"%@", host[@"name"] ?: @"电脑"];
        NSString *ip = [NSString stringWithFormat:@"%@", host[@"ip"] ?: @""];
        NSString *port = [NSString stringWithFormat:@"%@", host[@"port"] ?: @"8765"];
        NSDictionary *entry = @{@"name": name, @"ip": ip, @"port": port, @"platform": [self platformForHost:host]};
        NSInteger existing = NSNotFound;
        for (NSInteger i = 0; i < (NSInteger)merged.count; i++) {
            NSDictionary *old = merged[i];
            if ([old[@"name"] isEqual:name] || [old[@"ip"] isEqual:ip]) {
                existing = i;
                break;
            }
        }
        if (existing != NSNotFound) {
            [merged replaceObjectAtIndex:existing withObject:entry];
        } else {
            [merged insertObject:entry atIndex:0];
        }
    }
    while (merged.count > 8) {
        [merged removeLastObject];
    }
    self.knownHosts = merged;
    [self saveKnownHosts];
}

- (void)clearOfflineDevices {
    self.knownHosts = @[];
    [self saveKnownHosts];
    [self rebuildDeviceLists];
}

- (void)updateHosts:(NSArray<NSDictionary *> *)hosts {
    self.discoveredHosts = hosts ?: @[];
    [self mergeKnownHosts:self.discoveredHosts];
    NSMutableArray<NSDictionary *> *offline = [NSMutableArray array];
    for (NSDictionary *known in self.knownHosts) {
        BOOL online = NO;
        for (NSDictionary *host in self.discoveredHosts) {
            if ([known[@"name"] isEqual:host[@"name"]] || [known[@"ip"] isEqual:host[@"ip"]]) {
                online = YES;
                break;
            }
        }
        if (!online) {
            [offline addObject:known];
        }
    }
    self.offlineDevices = offline;
    [self rebuildDeviceLists];
}

- (void)clearStack:(UIStackView *)stack {
    for (UIView *view in stack.arrangedSubviews) {
        [stack removeArrangedSubview:view];
        [view removeFromSuperview];
    }
}

- (UIImage *)thumbnailForHost:(NSDictionary *)host online:(BOOL)online {
    CGSize size = CGSizeMake(118.0, 72.0);
    UIGraphicsImageRenderer *renderer = [[UIGraphicsImageRenderer alloc] initWithSize:size];
    return [renderer imageWithActions:^(UIGraphicsImageRendererContext *context) {
        CGContextRef ctx = context.CGContext;
        UIColor *top = online ? ldColor(0x0A84FF) : ldColor(0x8E9BB0);
        UIColor *bottom = online ? ldColor(0x32ADE6) : ldColor(0xB8C2D0);
        CGColorSpaceRef space = CGColorSpaceCreateDeviceRGB();
        CGFloat components[8] = {
            CGColorGetComponents(top.CGColor)[0], CGColorGetComponents(top.CGColor)[1], CGColorGetComponents(top.CGColor)[2], 1.0,
            CGColorGetComponents(bottom.CGColor)[0], CGColorGetComponents(bottom.CGColor)[1], CGColorGetComponents(bottom.CGColor)[2], 1.0,
        };
        CGGradientRef gradient = CGGradientCreateWithColorComponents(space, components, NULL, 2);
        CGContextDrawLinearGradient(ctx, gradient, CGPointMake(0, 0), CGPointMake(size.width, size.height), 0);
        CGGradientRelease(gradient);
        CGColorSpaceRelease(space);
        [[UIColor colorWithWhite:1.0 alpha:0.12] setFill];
        [[UIBezierPath bezierPathWithOvalInRect:CGRectMake(70, -18, 80, 80)] fill];
        NSString *platform = [self platformForHost:host];
        if ([platform isEqualToString:@"Android"]) {
            [[UIColor colorWithWhite:1.0 alpha:0.92] setFill];
            [[UIBezierPath bezierPathWithRoundedRect:CGRectMake(44, 16, 30, 42) cornerRadius:6.0] fill];
            [[UIColor colorWithWhite:0.15 alpha:0.75] setFill];
            [[UIBezierPath bezierPathWithOvalInRect:CGRectMake(57, 50, 4, 4)] fill];
        } else {
            [[UIColor colorWithWhite:1.0 alpha:0.92] setFill];
            [[UIBezierPath bezierPathWithRect:CGRectMake(42, 20, 14, 14)] fill];
            [[UIBezierPath bezierPathWithRect:CGRectMake(60, 20, 14, 14)] fill];
            [[UIBezierPath bezierPathWithRect:CGRectMake(42, 38, 14, 14)] fill];
            [[UIBezierPath bezierPathWithRect:CGRectMake(60, 38, 14, 14)] fill];
        }
    }];
}

- (void)addDeviceCardToStack:(UIStackView *)stack host:(NSDictionary *)host online:(BOOL)online index:(NSInteger)index {
    UIButton *card = [UIButton buttonWithType:UIButtonTypeCustom];
    card.backgroundColor = [UIColor whiteColor];
    card.layer.cornerRadius = 14.0;
    card.layer.borderWidth = 1.0;
    card.layer.borderColor = ldColor(0xE5E5EA).CGColor;
    card.tag = index;
    card.translatesAutoresizingMaskIntoConstraints = NO;
    [card.heightAnchor constraintEqualToConstant:88.0].active = YES;
    [card addTarget:self action:@selector(deviceCardTapped:) forControlEvents:UIControlEventTouchUpInside];

    UIImageView *thumb = [[UIImageView alloc] initWithImage:[self thumbnailForHost:host online:online]];
    thumb.layer.cornerRadius = 10.0;
    thumb.layer.masksToBounds = YES;
    thumb.contentMode = UIViewContentModeScaleAspectFill;
    thumb.translatesAutoresizingMaskIntoConstraints = NO;
    thumb.userInteractionEnabled = NO;
    [card addSubview:thumb];
    [NSLayoutConstraint activateConstraints:@[
        [thumb.leadingAnchor constraintEqualToAnchor:card.leadingAnchor constant:10.0],
        [thumb.centerYAnchor constraintEqualToAnchor:card.centerYAnchor],
        [thumb.widthAnchor constraintEqualToConstant:118.0],
        [thumb.heightAnchor constraintEqualToConstant:72.0],
    ]];

    if (online) {
        UILabel *badge = [[UILabel alloc] init];
        badge.text = @"● 在线";
        badge.textColor = [UIColor whiteColor];
        badge.font = [UIFont systemFontOfSize:10 weight:UIFontWeightBold];
        badge.backgroundColor = [UIColor colorWithWhite:0.0 alpha:0.45];
        badge.layer.cornerRadius = 8.0;
        badge.layer.masksToBounds = YES;
        badge.textAlignment = NSTextAlignmentCenter;
        badge.translatesAutoresizingMaskIntoConstraints = NO;
        badge.userInteractionEnabled = NO;
        [thumb addSubview:badge];
        [NSLayoutConstraint activateConstraints:@[
            [badge.topAnchor constraintEqualToAnchor:thumb.topAnchor constant:6.0],
            [badge.leadingAnchor constraintEqualToAnchor:thumb.leadingAnchor constant:6.0],
            [badge.widthAnchor constraintEqualToConstant:48.0],
            [badge.heightAnchor constraintEqualToConstant:18.0],
        ]];
    }

    UILabel *name = [self labelWithText:[NSString stringWithFormat:@"%@", host[@"name"] ?: @"电脑"] size:16 weight:UIFontWeightSemibold color:(online ? ldColor(0x1C1C1E) : ldColor(0x8E8E93))];
    name.lineBreakMode = NSLineBreakByTruncatingTail;
    name.userInteractionEnabled = NO;
    [card addSubview:name];
    UILabel *platform = [self labelWithText:[self platformForHost:host] size:11 weight:UIFontWeightRegular color:ldColor(0x8E8E93)];
    platform.userInteractionEnabled = NO;
    [card addSubview:platform];
    UILabel *chevron = [self labelWithText:@"›" size:20 weight:UIFontWeightMedium color:ldColor(0x8E8E93)];
    chevron.userInteractionEnabled = NO;
    [card addSubview:chevron];
    [NSLayoutConstraint activateConstraints:@[
        [name.leadingAnchor constraintEqualToAnchor:thumb.trailingAnchor constant:12.0],
        [name.topAnchor constraintEqualToAnchor:card.topAnchor constant:20.0],
        [name.trailingAnchor constraintEqualToAnchor:chevron.leadingAnchor constant:-6.0],
        [platform.leadingAnchor constraintEqualToAnchor:name.leadingAnchor],
        [platform.topAnchor constraintEqualToAnchor:name.bottomAnchor constant:4.0],
        [platform.trailingAnchor constraintEqualToAnchor:chevron.leadingAnchor constant:-6.0],
        [chevron.trailingAnchor constraintEqualToAnchor:card.trailingAnchor constant:-12.0],
        [chevron.centerYAnchor constraintEqualToAnchor:card.centerYAnchor],
    ]];
    [stack addArrangedSubview:card];
}

- (void)rebuildDeviceLists {
    [self clearStack:self.hostsStack];
    [self clearStack:self.offlineStack];
    NSInteger onlineCount = (NSInteger)self.discoveredHosts.count;
    NSInteger offlineCount = (NSInteger)self.offlineDevices.count;
    [self.onlineHeaderButton setTitle:[NSString stringWithFormat:@"在线设备 %ld  %@", (long)onlineCount, self.onlineCollapsed ? @"⌄" : @"⌃"] forState:UIControlStateNormal];
    [self.offlineHeaderButton setTitle:[NSString stringWithFormat:@"离线设备 %ld  %@", (long)offlineCount, self.offlineCollapsed ? @"⌄" : @"⌃"] forState:UIControlStateNormal];
    self.hostsStack.hidden = self.onlineCollapsed;
    if (!self.onlineCollapsed) {
        if (onlineCount == 0) {
            UILabel *empty = [self labelWithText:@"未发现电脑，点击刷新或到“远程协助”手动输入地址。" size:13 weight:UIFontWeightRegular color:ldColor(0x8E8E93)];
            [self.hostsStack addArrangedSubview:empty];
        } else {
            for (NSInteger i = 0; i < onlineCount; i++) {
                [self addDeviceCardToStack:self.hostsStack host:self.discoveredHosts[i] online:YES index:i];
            }
        }
    }
    self.offlineHeaderButton.hidden = !self.showAllDevices;
    self.offlineStack.hidden = !self.showAllDevices || self.offlineCollapsed;
    if (self.showAllDevices && !self.offlineCollapsed) {
        if (offlineCount == 0) {
            UILabel *empty = [self labelWithText:@"暂无离线设备" size:13 weight:UIFontWeightRegular color:ldColor(0x8E8E93)];
            [self.offlineStack addArrangedSubview:empty];
        } else {
            for (NSInteger i = 0; i < offlineCount; i++) {
                [self addDeviceCardToStack:self.offlineStack host:self.offlineDevices[i] online:NO index:i];
            }
        }
    }
    if (self.discovering) {
        self.discoveryStatusLabel.text = @"正在搜索局域网内的电脑…";
        self.discoveryStatusLabel.textColor = ldColor(0x0A84FF);
    } else if (onlineCount > 0) {
        self.discoveryStatusLabel.text = [NSString stringWithFormat:@"发现 %ld 台电脑，点击设备卡片直接连接。", (long)onlineCount];
        self.discoveryStatusLabel.textColor = ldColor(0x8E8E93);
    } else {
        self.discoveryStatusLabel.text = @"未发现电脑，点击刷新或到“远程协助”手动输入地址。";
        self.discoveryStatusLabel.textColor = ldColor(0x8E8E93);
    }
}

- (void)deviceCardTapped:(UIButton *)sender {
    NSArray<NSDictionary *> *list = sender.tag >= 0 && sender.tag < (NSInteger)self.discoveredHosts.count ? self.discoveredHosts : self.offlineDevices;
    NSInteger index = sender.tag;
    if (index < 0 || index >= (NSInteger)list.count) {
        return;
    }
    NSDictionary *host = list[index];
    self.ipField.text = [NSString stringWithFormat:@"%@", host[@"ip"] ?: @""];
    self.portField.text = [NSString stringWithFormat:@"%@", host[@"port"] ?: @"8765"];
    [self selectTab:1];
    [self connectTapped];
}

#pragma mark - Manual connect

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
    self.meFpsLabel.text = [NSString stringWithFormat:@"默认刷新率：%ld FPS", (long)self.selectedFps];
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
    [self rebuildDeviceLists];
    __weak typeof(self) weakSelf = self;
    [LDDiscovery discoverWithCompletion:^(NSArray<NSDictionary *> *hosts) {
        typeof(self) strongSelf = weakSelf;
        if (strongSelf == nil) {
            return;
        }
        strongSelf.discovering = NO;
        [strongSelf updateHosts:hosts];
    }];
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
        [self selectTab:1];
        [self setStatus:@"请输入电脑的网络地址，或从“我的设备”选择发现的电脑。" color:ldColor(0xFF3B30)];
        [self.ipField becomeFirstResponder];
        return;
    }
    NSInteger port = portText.integerValue;
    if (port < 1 || port > 65535) {
        [self selectTab:1];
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
