#import <UIKit/UIKit.h>

NS_ASSUME_NONNULL_BEGIN

@class RemoteView;

@protocol RemoteViewDelegate <NSObject>
@optional
- (void)remoteView:(RemoteView *)view didTapAtX:(CGFloat)x y:(CGFloat)y;
- (void)remoteView:(RemoteView *)view didBeginDragAtX:(CGFloat)x y:(CGFloat)y;
- (void)remoteView:(RemoteView *)view didMoveDragToX:(CGFloat)x y:(CGFloat)y;
- (void)remoteView:(RemoteView *)view didMoveRelativeX:(CGFloat)dx y:(CGFloat)dy;
- (void)remoteView:(RemoteView *)view didEndDragAtX:(CGFloat)x y:(CGFloat)y;
- (void)remoteView:(RemoteView *)view didRightClickAtX:(CGFloat)x y:(CGFloat)y;
- (void)remoteView:(RemoteView *)view didRightMouseDownAtX:(CGFloat)x y:(CGFloat)y;
- (void)remoteView:(RemoteView *)view didRightMouseUpAtX:(CGFloat)x y:(CGFloat)y;
- (void)remoteView:(RemoteView *)view didScrollWheel:(NSInteger)delta;
- (void)remoteViewDidAttemptBlockedAction:(RemoteView *)view;
@end

@interface RemoteView : UIView
@property(nonatomic, weak, nullable) id<RemoteViewDelegate> delegate;
@property(nonatomic, assign) BOOL controlEnabled;
@property(nonatomic, assign) CGFloat cursorX;
@property(nonatomic, assign) CGFloat cursorY;
@property(nonatomic, assign) BOOL cursorVisible;
@property(nonatomic, assign) BOOL cursorRelative;
@property(nonatomic, assign) BOOL pointerMode;
@property(nonatomic, assign, readonly) CGFloat zoom;
@property(nonatomic, assign, readonly) BOOL videoActive;
@property(nonatomic, assign, readonly) BOOL fullscreen;
- (void)setFrameImage:(UIImage *)image;
- (void)setVideoActive:(BOOL)active size:(CGSize)size;
- (void)setFullscreen:(BOOL)fullscreen;
- (void)zoomIn;
- (void)zoomOut;
- (void)resetZoom;
@end

NS_ASSUME_NONNULL_END
