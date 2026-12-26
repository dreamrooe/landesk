#import <UIKit/UIKit.h>
#import <AVFoundation/AVFoundation.h>
#import <CoreMedia/CoreMedia.h>

NS_ASSUME_NONNULL_BEGIN

typedef NS_ENUM(NSInteger, LDSessionState) {
    LDSessionStateIdle,
    LDSessionStateConnecting,
    LDSessionStateAuthenticating,
    LDSessionStateConnected,
    LDSessionStateDisconnected,
    LDSessionStateError
};

@interface LDHelloInfo : NSObject
@property(nonatomic, assign) NSInteger clientId;
@property(nonatomic, copy) NSString *hostName;
@property(nonatomic, copy) NSString *mode;
@property(nonatomic, copy) NSString *requestedMode;
@property(nonatomic, copy) NSString *modeReason;
@property(nonatomic, assign) NSInteger screenW;
@property(nonatomic, assign) NSInteger screenH;
@property(nonatomic, assign) NSInteger frameW;
@property(nonatomic, assign) NSInteger frameH;
@property(nonatomic, assign) NSInteger fps;
@property(nonatomic, copy) NSString *codec;
@property(nonatomic, assign) BOOL allowControl;
@property(nonatomic, copy) NSString *version;
@property(nonatomic, assign) CGFloat cursorX;
@property(nonatomic, assign) CGFloat cursorY;
@end

@class LanDeskSession;

@protocol LDSessionDelegate <NSObject>
@optional
- (void)session:(LanDeskSession *)session didChangeState:(LDSessionState)state message:(NSString *)message;
- (void)session:(LanDeskSession *)session didAuthenticate:(LDHelloInfo *)info;
- (void)session:(LanDeskSession *)session didReceiveFrame:(UIImage *)image seq:(uint32_t)seq;
- (void)session:(LanDeskSession *)session didReceiveVideoSampleBuffer:(CMSampleBufferRef)sampleBuffer;
- (void)session:(LanDeskSession *)session didChangeVideoSize:(CGSize)size;
- (void)session:(LanDeskSession *)session didUpdateStats:(CGFloat)fps kbps:(CGFloat)kbps;
- (void)session:(LanDeskSession *)session didReceiveClipboard:(NSString *)text;
- (void)session:(LanDeskSession *)session didReceiveToast:(NSString *)text;
- (void)session:(LanDeskSession *)session didChangeMode:(NSString *)mode reason:(NSString *)reason;
- (void)session:(LanDeskSession *)session fileStarted:(NSString *)name size:(int64_t)size index:(NSInteger)index total:(NSInteger)total;
- (void)session:(LanDeskSession *)session fileProgress:(NSString *)name sent:(int64_t)sent total:(int64_t)total index:(NSInteger)index totalFiles:(NSInteger)totalFiles;
- (void)session:(LanDeskSession *)session fileDone:(NSString *)name index:(NSInteger)index total:(NSInteger)total;
- (void)session:(LanDeskSession *)session fileError:(NSString *)name message:(NSString *)message;
- (void)session:(LanDeskSession *)session fileBatchDone:(NSInteger)count totalSize:(int64_t)totalSize;
@end

@interface LanDeskSession : NSObject
@property(nonatomic, weak, nullable) id<LDSessionDelegate> delegate;
@property(nonatomic, readonly) LDSessionState state;
@property(nonatomic, readonly, nullable) LDHelloInfo *info;
@property(nonatomic, readonly) NSString *lastClipboard;
@property(nonatomic, weak, nullable) AVSampleBufferDisplayLayer *videoLayer;

+ (instancetype)sharedSession;
+ (NSArray<NSNumber *> *)fpsOptions;
+ (NSInteger)defaultFps;
+ (NSInteger)normalizeFps:(NSInteger)fps;

- (void)connectHost:(NSString *)host
               port:(NSInteger)port
               mode:(NSString *)mode
               name:(NSString *)name;
- (void)connectHost:(NSString *)host
               port:(NSInteger)port
               mode:(NSString *)mode
               name:(NSString *)name
                fps:(NSInteger)fps;
- (void)disconnect;
- (BOOL)setFps:(NSInteger)fps;
- (void)setVideoLayer:(nullable AVSampleBufferDisplayLayer *)layer;

- (void)sendMouseMove:(CGFloat)nx ny:(CGFloat)ny;
- (void)sendMouseButton:(NSString *)action button:(NSString *)button x:(CGFloat)nx y:(CGFloat)ny;
- (void)sendWheel:(NSInteger)delta;
- (void)sendKey:(NSString *)action key:(NSString *)key;
- (void)sendCombo:(NSArray<NSString *> *)keys;
- (void)sendText:(NSString *)text;
- (void)sendClipboard:(NSString *)text;
- (void)sendFiles:(NSArray<NSURL *> *)urls;
@end

@interface LDDiscovery : NSObject
+ (void)discoverWithCompletion:(void (^)(NSArray<NSDictionary *> *hosts))completion;
@end

NS_ASSUME_NONNULL_END
