#import <UIKit/UIKit.h>
#import "HomeViewController.h"

@interface LDNavigationController : UINavigationController
@end

@implementation LDNavigationController

- (BOOL)shouldAutorotate {
    return self.topViewController != nil ? self.topViewController.shouldAutorotate : YES;
}

- (UIInterfaceOrientationMask)supportedInterfaceOrientations {
    return self.topViewController != nil ? [self.topViewController supportedInterfaceOrientations] : UIInterfaceOrientationMaskAllButUpsideDown;
}

@end

@interface LDAppDelegate : UIResponder <UIApplicationDelegate>
@property(nonatomic, strong) UIWindow *window;
@end

@implementation LDAppDelegate

- (BOOL)application:(UIApplication *)application didFinishLaunchingWithOptions:(NSDictionary *)launchOptions {
    self.window = [[UIWindow alloc] initWithFrame:UIScreen.mainScreen.bounds];
    HomeViewController *home = [[HomeViewController alloc] init];
    LDNavigationController *navigation = [[LDNavigationController alloc] initWithRootViewController:home];
    navigation.navigationBarHidden = YES;
    self.window.rootViewController = navigation;
    self.window.backgroundColor = [UIColor colorWithRed:242.0/255.0 green:242.0/255.0 blue:247.0/255.0 alpha:1.0];
    [self.window makeKeyAndVisible];
    return YES;
}

@end

int main(int argc, char *argv[]) {
    @autoreleasepool {
        return UIApplicationMain(argc, argv, nil, NSStringFromClass([LDAppDelegate class]));
    }
}
