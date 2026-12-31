#import "LanDeskSession.h"

#import <arpa/inet.h>
#import <CoreMedia/CoreMedia.h>
#import <ImageIO/ImageIO.h>
#import <VideoToolbox/VideoToolbox.h>
#import <ifaddrs.h>
#import <net/if.h>
#import <netinet/in.h>
#import <sys/socket.h>
#import <unistd.h>

static UIImage *ld_decode_jpeg_frame(NSData *data, NSInteger maxPixelSize) {
    if (data.length == 0) {
        return nil;
    }
    CGImageSourceRef source = CGImageSourceCreateWithData((__bridge CFDataRef)data, NULL);
    if (source == NULL) {
        return [UIImage imageWithData:data];
    }
    NSDictionary *options = @{
        (id)kCGImageSourceCreateThumbnailFromImageAlways: @YES,
        (id)kCGImageSourceCreateThumbnailWithTransform: @YES,
        (id)kCGImageSourceThumbnailMaxPixelSize: @(MAX(1, maxPixelSize)),
    };
    CGImageRef thumbnail = CGImageSourceCreateThumbnailAtIndex(source, 0, (__bridge CFDictionaryRef)options);
    CFRelease(source);
    if (thumbnail == NULL) {
        return [UIImage imageWithData:data];
    }
    UIImage *image = [UIImage imageWithCGImage:thumbnail];
    CGImageRelease(thumbnail);
    return image;
}

static NSString *const kLDAppName = @"LanDesk";
static NSString *const kLDVersion = @"2.5.9";
static NSString *const kLDDiscoveryMagic = @"LANDESK_DISCOVER_V1";
static const NSInteger kLDDiscoveryPort = 8766;
static const NSUInteger kLDMaxFrameSize = 8 * 1024 * 1024;
static const NSUInteger kLDMaxClipboardLength = 200000;
static const NSUInteger kLDMaxTextLength = 20000;
static const NSUInteger kLDFileChunkSize = 64 * 1024;

static CGFloat ld_clamp01(CGFloat value) {
    if (isnan(value)) {
        return 0.5;
    }
    return MAX(0.0, MIN(1.0, value));
}

static double ld_round5(CGFloat value) {
    return round(ld_clamp01(value) * 100000.0) / 100000.0;
}

static uint32_t ld_read_u32(const uint8_t *bytes) {
    return ((uint32_t)bytes[0] << 24) | ((uint32_t)bytes[1] << 16) | ((uint32_t)bytes[2] << 8) | (uint32_t)bytes[3];
}

static void ld_write_u32(uint8_t *bytes, uint32_t value) {
    bytes[0] = (uint8_t)((value >> 24) & 0xFF);
    bytes[1] = (uint8_t)((value >> 16) & 0xFF);
    bytes[2] = (uint8_t)((value >> 8) & 0xFF);
    bytes[3] = (uint8_t)(value & 0xFF);
}

static NSString *ld_string(id value, NSString *fallback) {
    if ([value isKindOfClass:NSString.class]) {
        return value;
    }
    return fallback;
}

static NSInteger ld_int(id value, NSInteger fallback) {
    if ([value isKindOfClass:NSNumber.class]) {
        return [value integerValue];
    }
    return fallback;
}

static BOOL ld_bool(id value, BOOL fallback) {
    if ([value isKindOfClass:NSNumber.class]) {
        return [value boolValue];
    }
    return fallback;
}

static double ld_double(id value, double fallback) {
    if ([value isKindOfClass:NSNumber.class]) {
        return [value doubleValue];
    }
    return fallback;
}

static NSArray<NSData *> *ld_h264_nal_units(NSData *data) {
    NSMutableArray<NSData *> *units = [NSMutableArray array];
    if (data.length < 4) {
        return units;
    }
    const uint8_t *bytes = data.bytes;
    NSUInteger length = data.length;
    NSUInteger i = 0;
    while (i + 3 < length) {
        if (bytes[i] == 0 && bytes[i + 1] == 0) {
            NSUInteger scLen = 0;
            if (bytes[i + 2] == 1) {
                scLen = 3;
            } else if (i + 3 < length && bytes[i + 2] == 0 && bytes[i + 3] == 1) {
                scLen = 4;
            }
            if (scLen > 0) {
                NSUInteger start = i + scLen;
                NSUInteger j = start;
                while (j + 2 < length) {
                    if (bytes[j] == 0 && bytes[j + 1] == 0 &&
                        (bytes[j + 2] == 1 || (j + 3 < length && bytes[j + 2] == 0 && bytes[j + 3] == 1))) {
                        break;
                    }
                    j++;
                }
                if (j > start) {
                    [units addObject:[data subdataWithRange:NSMakeRange(start, j - start)]];
                }
                i = j;
                continue;
            }
        }
        i++;
    }
    return units;
}

static NSData *ld_h264_parameter_set(NSArray<NSData *> *units, uint8_t wantedType) {
    for (NSData *unit in units) {
        if (unit.length > 0) {
            const uint8_t *bytes = unit.bytes;
            if ((bytes[0] & 0x1F) == wantedType) {
                return unit;
            }
        }
    }
    return nil;
}

static BOOL ld_h264_contains_keyframe(NSArray<NSData *> *units) {
    for (NSData *unit in units) {
        if (unit.length > 0) {
            const uint8_t *bytes = unit.bytes;
            if ((bytes[0] & 0x1F) == 5) {
                return YES;
            }
        }
    }
    return NO;
}

static NSData *ld_h264_avcc_payload(NSArray<NSData *> *units) {
    NSMutableData *avcc = [NSMutableData data];
    BOOL hasVcl = NO;
    for (NSData *unit in units) {
        if (unit.length == 0) {
            continue;
        }
        const uint8_t *bytes = unit.bytes;
        uint8_t type = bytes[0] & 0x1F;
        if (type == 7 || type == 8 || type == 9) {
            continue;
        }
        if (type == 1 || type == 5) {
            hasVcl = YES;
        }
        uint32_t length = (uint32_t)unit.length;
        uint8_t header[4] = {
            (uint8_t)((length >> 24) & 0xFF),
            (uint8_t)((length >> 16) & 0xFF),
            (uint8_t)((length >> 8) & 0xFF),
            (uint8_t)(length & 0xFF),
        };
        [avcc appendBytes:header length:4];
        [avcc appendData:unit];
    }
    return hasVcl ? avcc : nil;
}

@implementation LDHelloInfo
@end

@interface LDFrameData : NSObject
@property(nonatomic, strong) NSData *jpegData;
@property(nonatomic, assign) uint32_t seq;
@property(nonatomic, assign) NSInteger width;
@property(nonatomic, assign) NSInteger height;
@end

@implementation LDFrameData
@end

@interface LanDeskSession () <NSURLSessionDelegate> {
    NSInteger _generation;
    BOOL _finished;
    BOOL _manualClose;
    NSInteger _statsFrames;
    NSUInteger _statsBytes;
    CFAbsoluteTime _statsStart;
    NSLock *_frameLock;
    LDFrameData *_pendingFrame;
    BOOL _decoding;
    NSUInteger _droppedFrames;
    NSUInteger _rxDroppedSinceReport;
    NSUInteger _rxDecodedSinceReport;
    double _rxDecodeMsTotal;
    dispatch_queue_t _decodeQueue;
    dispatch_queue_t _fileQueue;
    NSCondition *_fileCondition;
    NSInteger _pendingTransferId;
    NSString *_pendingResult;
    BOOL _fileSending;
    NSInteger _nextTransferId;
    NSLock *_videoLock;
    BOOL _h264Failed;
    BOOL _h264NeedKeyframe;
    BOOL _h264FormatChanged;
    CMVideoFormatDescriptionRef _h264FormatDescription;
    NSData *_h264Sps;
    NSData *_h264Pps;
    NSInteger _h264Width;
    NSInteger _h264Height;
    CFAbsoluteTime _lastKeyframeRequest;
    BOOL _tlsFallbackTried;
    BOOL _usingTLS;
}
@property(nonatomic, readwrite) LDSessionState state;
@property(nonatomic, readwrite, strong, nullable) LDHelloInfo *info;
@property(nonatomic, readwrite, copy) NSString *lastClipboard;
@property(nonatomic, strong) NSURLSession *urlSession;
@property(nonatomic, strong) NSURLSessionWebSocketTask *task;
@property(nonatomic, copy) NSString *requestedMode;
@property(nonatomic, copy) NSString *clientName;
@property(nonatomic, assign) NSInteger requestedFps;
@property(nonatomic, copy) NSString *requestedCodec;
@property(nonatomic, copy) NSString *targetHost;
@property(nonatomic, assign) NSInteger targetPort;
@end

@implementation LanDeskSession

+ (instancetype)sharedSession {
    static LanDeskSession *instance;
    static dispatch_once_t onceToken;
    dispatch_once(&onceToken, ^{
        instance = [[LanDeskSession alloc] init];
    });
    return instance;
}

+ (NSArray<NSNumber *> *)fpsOptions {
    return @[@60, @90, @120, @144, @165, @180, @240];
}

+ (NSInteger)defaultFps {
    return 60;
}

+ (NSInteger)normalizeFps:(NSInteger)fps {
    return [[self fpsOptions] containsObject:@(fps)] ? fps : [self defaultFps];
}

- (instancetype)init {
    self = [super init];
    if (self) {
        _state = LDSessionStateIdle;
        _lastClipboard = @"";
        _frameLock = [[NSLock alloc] init];
        _decodeQueue = dispatch_queue_create("com.landesk.remote.decode", DISPATCH_QUEUE_SERIAL);
        _fileQueue = dispatch_queue_create("com.landesk.remote.files", DISPATCH_QUEUE_SERIAL);
        _fileCondition = [[NSCondition alloc] init];
        _pendingTransferId = -1;
        _nextTransferId = 1;
        _decodeMaxPixelSize = 2560;
        _requestedFps = [LanDeskSession defaultFps];
        _videoLock = [[NSLock alloc] init];
        _requestedCodec = @"h264";
        _h264NeedKeyframe = YES;
    }
    return self;
}

- (void)notifyState:(LDSessionState)state message:(NSString *)message {
    dispatch_async(dispatch_get_main_queue(), ^{
        id<LDSessionDelegate> delegate = self.delegate;
        if ([delegate respondsToSelector:@selector(session:didChangeState:message:)]) {
            [delegate session:self didChangeState:state message:message ?: @""];
        }
    });
}

- (void)finishWithState:(LDSessionState)state message:(NSString *)message {
    if (_finished) {
        return;
    }
    _finished = YES;
    self.state = state;
    [self failPendingTransfer:@"连接已断开"];
    [self notifyState:state message:message];
}

- (void)connectHost:(NSString *)host
               port:(NSInteger)port
               mode:(NSString *)mode
               name:(NSString *)name {
    [self connectHost:host port:port mode:mode name:name fps:[LanDeskSession defaultFps]];
}

- (void)connectHost:(NSString *)host
               port:(NSInteger)port
               mode:(NSString *)mode
               name:(NSString *)name
                fps:(NSInteger)fps {
    [self disconnect];
    host = [host stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
    if (host.length == 0 || port < 1 || port > 65535) {
        [self finishWithState:LDSessionStateError message:@"地址或端口不正确"];
        return;
    }
    _generation++;
    NSInteger gen = _generation;
    _finished = NO;
    _manualClose = NO;
    self.state = LDSessionStateConnecting;
    self.info = nil;
    self.lastClipboard = @"";
    self.requestedMode = [mode isEqualToString:@"control"] ? @"control" : @"view";
    self.clientName = name.length > 0 ? name : @"苹果手机";
    self.requestedFps = [LanDeskSession normalizeFps:fps];
    self.requestedCodec = @"h264";
    _tlsFallbackTried = NO;
    _usingTLS = NO;
    [self resetH264State];
    _statsFrames = 0;
    _statsBytes = 0;
    _statsStart = CFAbsoluteTimeGetCurrent();
    [_frameLock lock];
    _pendingFrame = nil;
    _droppedFrames = 0;
    _rxDroppedSinceReport = 0;
    _rxDecodedSinceReport = 0;
    _rxDecodeMsTotal = 0.0;
    _droppedFrames = 0;
    [_frameLock unlock];
    [self notifyState:LDSessionStateConnecting message:@"正在连接…"];

    NSString *cleanHost = host;
    if ([cleanHost hasPrefix:@"["] && [cleanHost hasSuffix:@"]"]) {
        cleanHost = [cleanHost substringWithRange:NSMakeRange(1, cleanHost.length - 2)];
    }
    self.targetHost = cleanHost;
    self.targetPort = port;
    [self startWebSocketWithTLS:NO generation:gen];
}

- (void)startWebSocketWithTLS:(BOOL)useTLS generation:(NSInteger)gen {
    if (gen != _generation) {
        return;
    }
    NSURLSessionWebSocketTask *oldTask = self.task;
    self.task = nil;
    if (oldTask != nil) {
        [oldTask cancelWithCloseCode:NSURLSessionWebSocketCloseCodeGoingAway reason:nil];
    }
    [self.urlSession invalidateAndCancel];
    self.urlSession = nil;
    NSString *cleanHost = self.targetHost ?: @"";
    NSString *hostPart = [cleanHost containsString:@":"] ? [NSString stringWithFormat:@"[%@]", cleanHost] : cleanHost;
    NSString *scheme = useTLS ? @"wss" : @"ws";
    NSString *urlString = [NSString stringWithFormat:@"%@://%@:%ld/", scheme, hostPart, (long)self.targetPort];
    NSURL *url = [NSURL URLWithString:urlString];
    if (url == nil) {
        [self finishWithState:LDSessionStateError message:@"地址格式不正确，请检查网络地址和端口"];
        return;
    }
    NSURLSessionConfiguration *config = [NSURLSessionConfiguration defaultSessionConfiguration];
    config.timeoutIntervalForRequest = 10.0;
    config.timeoutIntervalForResource = 0.0;
    self.urlSession = [NSURLSession sessionWithConfiguration:config delegate:self delegateQueue:nil];
    self.task = [self.urlSession webSocketTaskWithURL:url];
    self.task.maximumMessageSize = kLDMaxFrameSize;
    [self.task resume];
    [self receiveNextForGeneration:gen];
}

- (void)URLSession:(NSURLSession *)session didReceiveChallenge:(NSURLAuthenticationChallenge *)challenge completionHandler:(void (^)(NSURLSessionAuthChallengeDisposition, NSURLCredential *))completionHandler {
    if ([challenge.protectionSpace.authenticationMethod isEqualToString:NSURLAuthenticationMethodServerTrust] && challenge.protectionSpace.serverTrust != NULL) {
        completionHandler(NSURLSessionAuthChallengeUseCredential, [NSURLCredential credentialForTrust:challenge.protectionSpace.serverTrust]);
    } else {
        completionHandler(NSURLSessionAuthChallengePerformDefaultHandling, nil);
    }
}

- (BOOL)shouldFallbackToTLS:(NSError *)error {
    switch (error.code) {
        case NSURLErrorCannotConnectToHost:
        case NSURLErrorCannotFindHost:
        case NSURLErrorTimedOut:
        case NSURLErrorNetworkConnectionLost:
        case NSURLErrorNotConnectedToInternet:
        case NSURLErrorSecureConnectionFailed:
        case NSURLErrorServerCertificateUntrusted:
            return YES;
        default:
            return NO;
    }
}

- (void)disconnect {
    _generation++;
    _manualClose = YES;
    _finished = YES;
    self.state = LDSessionStateDisconnected;
    [self resetH264State];
    [self failPendingTransfer:@"连接已断开"];
    NSURLSessionWebSocketTask *task = self.task;
    self.task = nil;
    if (task != nil) {
        [task cancelWithCloseCode:NSURLSessionWebSocketCloseCodeNormalClosure reason:nil];
    }
    [self.urlSession invalidateAndCancel];
    self.urlSession = nil;
    [self notifyState:LDSessionStateDisconnected message:@"已断开连接"];
}

- (void)receiveNextForGeneration:(NSInteger)gen {
    NSURLSessionWebSocketTask *task = self.task;
    if (task == nil || gen != _generation) {
        return;
    }
    __weak typeof(self) weakSelf = self;
    [task receiveMessageWithCompletionHandler:^(NSURLSessionWebSocketMessage *message, NSError *error) {
        typeof(self) strongSelf = weakSelf;
        if (strongSelf == nil || gen != strongSelf->_generation || strongSelf.task != task) {
            return;
        }
        if (error != nil) {
            if (strongSelf->_manualClose) {
                return;
            }
            if (!strongSelf->_tlsFallbackTried && [strongSelf shouldFallbackToTLS:error]) {
                strongSelf->_tlsFallbackTried = YES;
                strongSelf->_usingTLS = YES;
                [strongSelf notifyState:LDSessionStateConnecting message:@"正在尝试加密连接…"];
                [strongSelf startWebSocketWithTLS:YES generation:gen];
                return;
            }
            [strongSelf finishWithState:LDSessionStateError message:[strongSelf friendlyError:error]];
            return;
        }
        if (message.type == NSURLSessionWebSocketMessageTypeString) {
            [strongSelf handleText:message.string generation:gen];
        } else if (message.type == NSURLSessionWebSocketMessageTypeData) {
            [strongSelf handleBinary:message.data generation:gen];
        }
        [strongSelf receiveNextForGeneration:gen];
    }];
}

- (NSString *)friendlyError:(NSError *)error {
    switch (error.code) {
        case NSURLErrorCannotConnectToHost:
        case NSURLErrorCannotFindHost:
            return @"连接被拒绝：请确认电脑已开启被控，且网络地址和端口正确";
        case NSURLErrorTimedOut:
            return @"连接超时：请检查手机/电视与电脑是否在同一局域网，以及电脑防火墙是否放行";
        case NSURLErrorNotConnectedToInternet:
        case NSURLErrorNetworkConnectionLost:
            return _tlsFallbackTried ? @"网络不可用或连接已断开：请确认电脑已开启被控、手机与电脑在同一网络；若被控端开启了 TLS 加密，请确认手机端已更新到最新版" : @"网络不可用或连接已断开";
        case NSURLErrorAppTransportSecurityRequiresSecureConnection:
            return @"连接被系统安全策略拦截";
        default:
            return [NSString stringWithFormat:@"连接失败：%@", error.localizedDescription ?: @"未知错误"];
    }
}

- (void)handleText:(NSString *)text generation:(NSInteger)gen {
    if (gen != _generation || text == nil) {
        return;
    }
    NSData *data = [text dataUsingEncoding:NSUTF8StringEncoding];
    id object = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
    if (![object isKindOfClass:NSDictionary.class]) {
        return;
    }
    NSDictionary *message = object;
    NSString *type = ld_string(message[@"type"], @"");
    if ([type isEqualToString:@"challenge"]) {
        self.state = LDSessionStateAuthenticating;
        [self notifyState:LDSessionStateAuthenticating message:@"正在连接…"];
        NSDictionary *auth = @{
            @"type": @"auth",
            @"role": @"controller",
            @"mode": self.requestedMode,
            @"name": self.clientName,
            @"fps": @(self.requestedFps),
            @"codec": self.requestedCodec,
            @"resolution": @"720p",
            @"app": kLDAppName,
            @"version": kLDVersion,
            @"conflict_choice": @YES,
        };
        [self sendJSON:auth];
    } else if ([type isEqualToString:@"error"]) {
        NSString *msg = ld_string(message[@"message"], @"连接被拒绝");
        [self finishWithState:LDSessionStateError message:msg];
        [self.task cancelWithCloseCode:NSURLSessionWebSocketCloseCodeNormalClosure reason:nil];
    } else if ([type isEqualToString:@"control_conflict"]) {
        NSString *current = ld_string(message[@"current_controller"], @"其他控制端");
        __weak typeof(self) weakSelf = self;
        dispatch_async(dispatch_get_main_queue(), ^{
            id<LDSessionDelegate> delegate = weakSelf.delegate;
            if (delegate != nil && [delegate respondsToSelector:@selector(session:didReceiveControlConflict:handler:)]) {
                [delegate session:weakSelf didReceiveControlConflict:current handler:^(NSString *choice) {
                    [weakSelf sendConflictChoice:choice];
                }];
            } else {
                [weakSelf sendConflictChoice:@"view"];
            }
        });
    } else if ([type isEqualToString:@"taken_over"]) {
        NSString *by = ld_string(message[@"by"], @"");
        NSString *msg = ld_string(message[@"message"], @"你已被其他控制端接管");
        dispatch_async(dispatch_get_main_queue(), ^{
            id<LDSessionDelegate> delegate = self.delegate;
            if ([delegate respondsToSelector:@selector(session:wasTakenOverBy:message:)]) {
                [delegate session:self wasTakenOverBy:by message:msg];
            }
        });
    } else if ([type isEqualToString:@"hello_ok"]) {
        LDHelloInfo *hello = [self parseHello:message];
        self.info = hello;
        self.state = LDSessionStateConnected;
        self.requestedCodec = [hello.codec isEqualToString:@"h264"] ? @"h264" : @"jpeg";
        dispatch_async(dispatch_get_main_queue(), ^{
            id<LDSessionDelegate> delegate = self.delegate;
            if ([delegate respondsToSelector:@selector(session:didAuthenticate:)]) {
                [delegate session:self didAuthenticate:hello];
            }
        });
        [self notifyState:LDSessionStateConnected message:@"已连接"];
    } else if ([type isEqualToString:@"clipboard"]) {
        NSString *clip = ld_string(message[@"text"], @"");
        self.lastClipboard = clip;
        dispatch_async(dispatch_get_main_queue(), ^{
            id<LDSessionDelegate> delegate = self.delegate;
            if ([delegate respondsToSelector:@selector(session:didReceiveClipboard:)]) {
                [delegate session:self didReceiveClipboard:clip];
            }
        });
    } else if ([type isEqualToString:@"toast"]) {
        NSString *toast = ld_string(message[@"text"], @"");
        dispatch_async(dispatch_get_main_queue(), ^{
            id<LDSessionDelegate> delegate = self.delegate;
            if ([delegate respondsToSelector:@selector(session:didReceiveToast:)]) {
                [delegate session:self didReceiveToast:toast];
            }
        });
    } else if ([type isEqualToString:@"fps_changed"]) {
        NSInteger fps = [LanDeskSession normalizeFps:ld_int(message[@"fps"], self.requestedFps)];
        self.requestedFps = fps;
        LDHelloInfo *current = self.info;
        if (current != nil) {
            current.fps = fps;
        }
    } else if ([type isEqualToString:@"codec_changed"]) {
        NSString *codec = [ld_string(message[@"codec"], @"") isEqualToString:@"h264"] ? @"h264" : @"jpeg";
        self.requestedCodec = codec;
        LDHelloInfo *current = self.info;
        if (current != nil) {
            current.codec = codec;
        }
        if ([codec isEqualToString:@"jpeg"]) {
            [_videoLock lock];
            _h264Failed = YES;
            _h264NeedKeyframe = YES;
            [_videoLock unlock];
            dispatch_async(dispatch_get_main_queue(), ^{
                id<LDSessionDelegate> delegate = self.delegate;
                if ([delegate respondsToSelector:@selector(session:didChangeVideoSize:)]) {
                    [delegate session:self didChangeVideoSize:CGSizeZero];
                }
            });
        } else {
            [_videoLock lock];
            _h264Failed = NO;
            _h264NeedKeyframe = YES;
            [_videoLock unlock];
            [self requestKeyframe];
        }
    } else if ([type isEqualToString:@"mode_changed"]) {
        NSString *mode = [ld_string(message[@"mode"], @"") isEqualToString:@"control"] ? @"control" : @"view";
        NSString *reason = ld_string(message[@"reason"], @"");
        LDHelloInfo *current = self.info;
        if (current != nil) {
            current.mode = mode;
            current.modeReason = reason;
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            id<LDSessionDelegate> delegate = self.delegate;
            if ([delegate respondsToSelector:@selector(session:didChangeMode:reason:)]) {
                [delegate session:self didChangeMode:mode reason:reason];
            }
        });
    } else if ([type isEqualToString:@"file_accept"]) {
        [self completeTransfer:ld_int(message[@"transfer_id"], -1) result:@"accept"];
    } else if ([type isEqualToString:@"file_received"]) {
        [self completeTransfer:ld_int(message[@"transfer_id"], -1) result:@"received"];
    } else if ([type isEqualToString:@"file_error"]) {
        NSInteger transferId = ld_int(message[@"transfer_id"], -1);
        NSString *msg = ld_string(message[@"message"], @"文件传输失败");
        [self completeTransfer:transferId result:[@"error:" stringByAppendingString:msg]];
    } else if ([type isEqualToString:@"file_batch_done"]) {
        NSInteger count = ld_int(message[@"count"], 0);
        int64_t totalSize = (int64_t)ld_int(message[@"total_size"], 0);
        dispatch_async(dispatch_get_main_queue(), ^{
            id<LDSessionDelegate> delegate = self.delegate;
            if ([delegate respondsToSelector:@selector(session:fileBatchDone:totalSize:)]) {
                [delegate session:self fileBatchDone:count totalSize:totalSize];
            }
        });
    } else if ([type isEqualToString:@"video_changed"]) {
        LDHelloInfo *current = self.info;
        if (current != nil) {
            if (message[@"quality"] != nil) current.quality = ld_string(message[@"quality"], current.quality);
            if (message[@"resolution"] != nil) current.resolution = ld_string(message[@"resolution"], current.resolution);
            if (message[@"color_mode"] != nil) current.colorMode = ld_string(message[@"color_mode"], current.colorMode);
            if (message[@"hardware"] != nil) current.hardware = ld_bool(message[@"hardware"], current.hardware);
            if (message[@"bitrate_kbps"] != nil) current.bitrateKbps = ld_int(message[@"bitrate_kbps"], current.bitrateKbps);
            if (message[@"custom_crf"] != nil) current.customCrf = ld_int(message[@"custom_crf"], current.customCrf);
            if (message[@"codec"] != nil) current.codec = ld_string(message[@"codec"], current.codec);
        }
    } else if ([type isEqualToString:@"monitor_changed"]) {
        LDHelloInfo *current = self.info;
        if (current != nil) {
            current.monitor = ld_int(message[@"monitor"], current.monitor);
            current.monitorCount = MAX(1, ld_int(message[@"monitor_count"], current.monitorCount));
        }
    } else if ([type isEqualToString:@"cursor_state"]) {
        BOOL visible = ld_bool(message[@"visible"], YES);
        BOOL relative = ld_bool(message[@"relative"], !visible);
        LDHelloInfo *current = self.info;
        if (current != nil) {
            current.cursorVisible = visible;
            current.cursorRelative = relative;
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            id<LDSessionDelegate> delegate = self.delegate;
            if ([delegate respondsToSelector:@selector(session:didUpdateCursorVisible:relative:)]) {
                [delegate session:self didUpdateCursorVisible:visible relative:relative];
            }
        });
    } else if ([type isEqualToString:@"game_mode_changed"]) {
        BOOL enabled = ld_bool(message[@"enabled"], NO);
        BOOL gamepadAvailable = ld_bool(message[@"gamepad_available"], NO);
        LDHelloInfo *current = self.info;
        if (current != nil) {
            current.gameMode = enabled;
            current.gamepadAvailable = gamepadAvailable;
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            id<LDSessionDelegate> delegate = self.delegate;
            if ([delegate respondsToSelector:@selector(session:didChangeGameMode:gamepadAvailable:)]) {
                [delegate session:self didChangeGameMode:enabled gamepadAvailable:gamepadAvailable];
            }
        });
    } else if ([type isEqualToString:@"stats"]) {
        CGFloat fps = (CGFloat)ld_double(message[@"fps"], 0.0);
        CGFloat kbps = (CGFloat)ld_double(message[@"kbps"], 0.0);
        NSInteger dropped = ld_int(message[@"dropped"], 0);
        NSInteger targetFps = ld_int(message[@"target_fps"], self.requestedFps);
        NSString *quality = ld_string(message[@"quality"], @"high");
        LDHelloInfo *current = self.info;
        if (current != nil) {
            current.targetFps = targetFps;
            current.quality = quality;
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            id<LDSessionDelegate> delegate = self.delegate;
            if ([delegate respondsToSelector:@selector(session:didUpdateNetworkStats:kbps:dropped:targetFps:quality:)]) {
                [delegate session:self didUpdateNetworkStats:fps kbps:kbps dropped:dropped targetFps:targetFps quality:quality];
            }
        });
    } else if ([type isEqualToString:@"pong"]) {
        double sent = ld_double(message[@"t"], 0.0);
        if (sent > 0.0) {
            CGFloat latency = (CGFloat)MAX(0.0, ([[NSDate date] timeIntervalSince1970] - sent) * 1000.0);
            dispatch_async(dispatch_get_main_queue(), ^{
                id<LDSessionDelegate> delegate = self.delegate;
                if ([delegate respondsToSelector:@selector(session:didUpdateLatency:)]) {
                    [delegate session:self didUpdateLatency:latency];
                }
            });
        }
    }
}

- (LDHelloInfo *)parseHello:(NSDictionary *)message {
    LDHelloInfo *hello = [[LDHelloInfo alloc] init];
    hello.clientId = ld_int(message[@"client_id"], 0);
    hello.hostName = ld_string(message[@"host_name"], @"电脑");
    hello.mode = [ld_string(message[@"mode"], @"") isEqualToString:@"control"] ? @"control" : @"view";
    hello.requestedMode = [ld_string(message[@"requested_mode"], self.requestedMode) isEqualToString:@"control"] ? @"control" : @"view";
    hello.modeReason = ld_string(message[@"mode_reason"], @"");
    hello.screenW = ld_int(message[@"screen_w"], 0);
    hello.screenH = ld_int(message[@"screen_h"], 0);
    hello.frameW = ld_int(message[@"frame_w"], 0);
    hello.frameH = ld_int(message[@"frame_h"], 0);
    hello.fps = [LanDeskSession normalizeFps:ld_int(message[@"fps"], [LanDeskSession defaultFps])];
    hello.codec = [ld_string(message[@"codec"], @"jpeg") isEqualToString:@"h264"] ? @"h264" : @"jpeg";
    hello.allowControl = ld_bool(message[@"allow_control"], YES);
    hello.version = ld_string(message[@"version"], @"");
    hello.cursorX = (CGFloat)ld_double(message[@"cursor_x"], 0.5);
    hello.cursorY = (CGFloat)ld_double(message[@"cursor_y"], 0.5);
    hello.cursorVisible = ld_bool(message[@"cursor_visible"], YES);
    hello.cursorRelative = ld_bool(message[@"cursor_relative"], NO);
    hello.gameMode = ld_bool(message[@"game_mode"], NO);
    hello.gamepadAvailable = ld_bool(message[@"gamepad_available"], NO);
    hello.targetFps = ld_int(message[@"target_fps"], hello.fps);
    hello.quality = ld_string(message[@"quality"], @"high");
    hello.resolution = ld_string(message[@"resolution"], @"native");
    hello.colorMode = ld_string(message[@"color_mode"], @"420");
    hello.hardware = ld_bool(message[@"hardware"], YES);
    hello.bitrateKbps = ld_int(message[@"bitrate_kbps"], 0);
    hello.customCrf = ld_int(message[@"custom_crf"], 20);
    hello.monitor = ld_int(message[@"monitor"], 0);
    hello.monitorCount = MAX(1, ld_int(message[@"monitor_count"], 1));
    hello.mac = ld_string(message[@"mac"], @"");
    return hello;
}

- (void)handleBinary:(NSData *)data generation:(NSInteger)gen {
    if (gen != _generation || data.length < 20) {
        return;
    }
    const uint8_t *bytes = data.bytes;
    BOOL isH264 = bytes[0] == 'L' && bytes[1] == 'D' && bytes[2] == 'H' && bytes[3] == '1';
    BOOL isJpeg = bytes[0] == 'L' && bytes[1] == 'D' && bytes[2] == 'F' && bytes[3] == '1';
    if (!isH264 && !isJpeg) {
        return;
    }
    uint32_t seq = ld_read_u32(bytes + 4);
    uint32_t width = ld_read_u32(bytes + 8);
    uint32_t height = ld_read_u32(bytes + 12);
    uint32_t jpegLength = ld_read_u32(bytes + 16);
    if (width == 0 || height == 0 || width > 16384 || height > 16384) {
        return;
    }
    if (jpegLength == 0 || jpegLength > kLDMaxFrameSize || 20 + (NSUInteger)jpegLength > data.length) {
        return;
    }
    _receivedFrameCount++;
    _statsFrames++;
    _statsBytes += data.length;
    CFAbsoluteTime now = CFAbsoluteTimeGetCurrent();
    double elapsed = now - _statsStart;
    if (elapsed >= 1.0) {
        CGFloat fps = (CGFloat)(_statsFrames / elapsed);
        CGFloat kbps = (CGFloat)(_statsBytes / elapsed / 1024.0);
        _statsFrames = 0;
        _statsBytes = 0;
        _statsStart = now;
        dispatch_async(dispatch_get_main_queue(), ^{
            id<LDSessionDelegate> delegate = self.delegate;
            if ([delegate respondsToSelector:@selector(session:didUpdateStats:kbps:)]) {
                [delegate session:self didUpdateStats:fps kbps:kbps];
            }
        });
        [_frameLock lock];
        NSInteger reportDropped = (NSInteger)_rxDroppedSinceReport;
        NSUInteger reportDecoded = _rxDecodedSinceReport;
        double reportDecodeMs = _rxDecodeMsTotal;
        _rxDroppedSinceReport = 0;
        _rxDecodedSinceReport = 0;
        _rxDecodeMsTotal = 0.0;
        [_frameLock unlock];
        double avgDecodeMs = reportDecoded > 0 ? reportDecodeMs / (double)reportDecoded : 0.0;
        [self sendJSON:@{
            @"type": @"rx_report",
            @"rx_fps": @((double)fps),
            @"decode_ms": @(avgDecodeMs),
            @"dropped": @(reportDropped),
            @"need_keyframe": @NO,
        }];
    }
    if (isH264) {
        NSData *payload = [data subdataWithRange:NSMakeRange(20, jpegLength)];
        [self handleH264Payload:payload seq:seq width:width height:height];
        return;
    }
    LDFrameData *frame = [[LDFrameData alloc] init];
    frame.jpegData = [data subdataWithRange:NSMakeRange(20, jpegLength)];
    frame.seq = seq;
    frame.width = (NSInteger)width;
    frame.height = (NSInteger)height;
    BOOL startDecode = NO;
    [_frameLock lock];
    if (_pendingFrame != nil) {
        _droppedFrames++;
        _rxDroppedSinceReport++;
    }
    _pendingFrame = frame;
    if (!_decoding) {
        _decoding = YES;
        startDecode = YES;
    }
    [_frameLock unlock];
    if (startDecode) {
        dispatch_async(_decodeQueue, ^{
            [self decodeLoopForGeneration:gen];
        });
    }
}

- (void)decodeLoopForGeneration:(NSInteger)gen {
    BOOL reportedDecodeError = NO;
    while (YES) {
        LDFrameData *frame = nil;
        [_frameLock lock];
        frame = _pendingFrame;
        _pendingFrame = nil;
        if (frame == nil) {
            _decoding = NO;
            [_frameLock unlock];
            break;
        }
        [_frameLock unlock];
        if (gen != _generation) {
            continue;
        }
        CFAbsoluteTime decodeStart = CFAbsoluteTimeGetCurrent();
        UIImage *image = ld_decode_jpeg_frame(frame.jpegData, self.decodeMaxPixelSize);
        double decodeMs = (CFAbsoluteTimeGetCurrent() - decodeStart) * 1000.0;
        if (image != nil) {
            [_frameLock lock];
            _rxDecodedSinceReport++;
            _rxDecodeMsTotal += decodeMs;
            [_frameLock unlock];
        }
        if (image == nil) {
            _decodeFailureCount++;
            if (!reportedDecodeError) {
                reportedDecodeError = YES;
                NSLog(@"[LanDesk] JPEG frame decode failed (%ld bytes)", (long)frame.jpegData.length);
                dispatch_async(dispatch_get_main_queue(), ^{
                    id<LDSessionDelegate> delegate = self.delegate;
                    if ([delegate respondsToSelector:@selector(session:didReceiveToast:)]) {
                        [delegate session:self didReceiveToast:@"画面解码失败，请尝试切换视频编码"];
                    }
                });
            }
            continue;
        }
        _decodedFrameCount++;
        uint32_t seq = frame.seq;
        dispatch_async(dispatch_get_main_queue(), ^{
            if (gen != self->_generation) {
                return;
            }
            id<LDSessionDelegate> delegate = self.delegate;
            if ([delegate respondsToSelector:@selector(session:didReceiveFrame:seq:)]) {
                [delegate session:self didReceiveFrame:image seq:seq];
            }
        });
    }
}

- (void)resetH264State {
    [_videoLock lock];
    if (_h264FormatDescription != NULL) {
        CFRelease(_h264FormatDescription);
        _h264FormatDescription = NULL;
    }
    _h264Sps = nil;
    _h264Pps = nil;
    _h264Failed = NO;
    _h264NeedKeyframe = YES;
    _h264FormatChanged = NO;
    _h264Width = 0;
    _h264Height = 0;
    [_videoLock unlock];
}

- (void)setVideoLayer:(AVSampleBufferDisplayLayer *)layer {
    _videoLayer = layer;
    if (layer != nil) {
        [_videoLock lock];
        _h264NeedKeyframe = YES;
        [_videoLock unlock];
        [self requestKeyframe];
    }
}

- (void)requestKeyframe {
    [_videoLock lock];
    [self requestKeyframeLocked];
    [_videoLock unlock];
}

- (void)requestKeyframeLocked {
    CFAbsoluteTime now = CFAbsoluteTimeGetCurrent();
    if (now - _lastKeyframeRequest < 0.15) {
        return;
    }
    _lastKeyframeRequest = now;
    [self sendJSON:@{@"type": @"keyframe"}];
}

- (void)fallbackToJpeg {
    [_videoLock lock];
    if (_h264Failed) {
        [_videoLock unlock];
        return;
    }
    _h264Failed = YES;
    _h264NeedKeyframe = YES;
    [_videoLock unlock];
    NSLog(@"[LanDesk] H.264 decode failed; switching host codec to JPEG");
    self.requestedCodec = @"jpeg";
    LDHelloInfo *current = self.info;
    if (current != nil) {
        current.codec = @"jpeg";
    }
    [self sendJSON:@{@"type": @"set_codec", @"codec": @"jpeg"}];
    dispatch_async(dispatch_get_main_queue(), ^{
        id<LDSessionDelegate> delegate = self.delegate;
        if ([delegate respondsToSelector:@selector(session:didChangeVideoSize:)]) {
            [delegate session:self didChangeVideoSize:CGSizeZero];
        }
    });
}

- (void)handleH264Payload:(NSData *)payload seq:(uint32_t)seq width:(uint32_t)width height:(uint32_t)height {
    NSArray<NSData *> *units = ld_h264_nal_units(payload);
    if (units.count == 0) {
        return;
    }
    BOOL keyframe = ld_h264_contains_keyframe(units);
    [_videoLock lock];
    if (_h264Failed) {
        [_videoLock unlock];
        return;
    }
    if (_h264NeedKeyframe && !keyframe) {
        [self requestKeyframeLocked];
        [_videoLock unlock];
        [_frameLock lock];
        _droppedFrames++;
        [_frameLock unlock];
        return;
    }
    [_videoLock unlock];

    NSData *sps = ld_h264_parameter_set(units, 7);
    NSData *pps = ld_h264_parameter_set(units, 8);
    if (sps != nil && pps != nil) {
        [_videoLock lock];
        BOOL changed = (_h264FormatDescription == NULL || _h264Sps == nil || _h264Pps == nil ||
                        ![_h264Sps isEqualToData:sps] || ![_h264Pps isEqualToData:pps]);
        [_videoLock unlock];
        if (changed) {
            CMVideoFormatDescriptionRef desc = NULL;
            const uint8_t *params[2] = {sps.bytes, pps.bytes};
            size_t sizes[2] = {sps.length, pps.length};
            OSStatus status = CMVideoFormatDescriptionCreateFromH264ParameterSets(kCFAllocatorDefault, 2, params, sizes, 4, &desc);
            if (status != noErr || desc == NULL) {
                [self fallbackToJpeg];
                return;
            }
            [_videoLock lock];
            if (_h264FormatDescription != NULL) {
                CFRelease(_h264FormatDescription);
            }
            _h264FormatDescription = desc;
            _h264Sps = sps;
            _h264Pps = pps;
            _h264FormatChanged = YES;
            if (keyframe) {
                _h264NeedKeyframe = NO;
            }
            [_videoLock unlock];
        } else if (keyframe) {
            [_videoLock lock];
            _h264NeedKeyframe = NO;
            [_videoLock unlock];
        }
    }
    if (keyframe) {
        [_videoLock lock];
        BOOL hasFormat = _h264FormatDescription != NULL;
        if (hasFormat) {
            _h264NeedKeyframe = NO;
        }
        [_videoLock unlock];
        if (!hasFormat) {
            [self requestKeyframe];
            return;
        }
    }

    NSData *avcc = ld_h264_avcc_payload(units);
    if (avcc.length == 0) {
        return;
    }
    CMVideoFormatDescriptionRef desc = NULL;
    BOOL formatChanged = NO;
    [_videoLock lock];
    if (_h264FormatDescription != NULL) {
        desc = (CMVideoFormatDescriptionRef)CFRetain(_h264FormatDescription);
    }
    formatChanged = _h264FormatChanged;
    _h264FormatChanged = NO;
    [_videoLock unlock];
    if (desc == NULL) {
        [self requestKeyframe];
        return;
    }

    CMBlockBufferRef blockBuffer = NULL;
    OSStatus status = CMBlockBufferCreateWithMemoryBlock(kCFAllocatorDefault, NULL, avcc.length, kCFAllocatorDefault, NULL, 0, avcc.length, 0, &blockBuffer);
    if (status != noErr || blockBuffer == NULL) {
        CFRelease(desc);
        [self fallbackToJpeg];
        return;
    }
    status = CMBlockBufferReplaceDataBytes(avcc.bytes, blockBuffer, 0, avcc.length);
    if (status != noErr) {
        CFRelease(blockBuffer);
        CFRelease(desc);
        [self fallbackToJpeg];
        return;
    }
    int32_t fps = (int32_t)MAX(1, self.requestedFps);
    CMSampleTimingInfo timing = {
        .duration = CMTimeMake(1, fps),
        .presentationTimeStamp = CMTimeMake((int64_t)seq, fps),
        .decodeTimeStamp = kCMTimeInvalid,
    };
    size_t sampleSize = avcc.length;
    CMSampleBufferRef sampleBuffer = NULL;
    status = CMSampleBufferCreate(kCFAllocatorDefault, blockBuffer, true, NULL, NULL, desc, 1, 1, &timing, 1, &sampleSize, &sampleBuffer);
    CFRelease(blockBuffer);
    CFRelease(desc);
    if (status != noErr || sampleBuffer == NULL) {
        [self fallbackToJpeg];
        return;
    }
    CMSetAttachment(sampleBuffer, kCMSampleAttachmentKey_DisplayImmediately, kCFBooleanTrue, kCMAttachmentMode_ShouldPropagate);
    if (keyframe) {
        CMSetAttachment(sampleBuffer, kCMSampleBufferAttachmentKey_ForceKeyFrame, kCFBooleanTrue, kCMAttachmentMode_ShouldPropagate);
    }
    _decodedFrameCount++;
    CFRetain(sampleBuffer);
    dispatch_async(dispatch_get_main_queue(), ^{
        id<LDSessionDelegate> delegate = self.delegate;
        if ([delegate respondsToSelector:@selector(session:didReceiveVideoSampleBuffer:)]) {
            [delegate session:self didReceiveVideoSampleBuffer:sampleBuffer];
            CFRelease(sampleBuffer);
            return;
        }
        AVSampleBufferDisplayLayer *layer = self.videoLayer;
        if (layer == nil) {
            CFRelease(sampleBuffer);
            return;
        }
        if (formatChanged || layer.status == AVQueuedSampleBufferRenderingStatusFailed || layer.requiresFlushToResumeDecoding) {
            [layer flush];
        }
        [layer enqueueSampleBuffer:sampleBuffer];
        if (layer.status == AVQueuedSampleBufferRenderingStatusFailed) {
            [layer flush];
            [self requestKeyframe];
        }
        CFRelease(sampleBuffer);
    });

    if ((NSInteger)width != _h264Width || (NSInteger)height != _h264Height) {
        _h264Width = (NSInteger)width;
        _h264Height = (NSInteger)height;
        dispatch_async(dispatch_get_main_queue(), ^{
            id<LDSessionDelegate> delegate = self.delegate;
            if ([delegate respondsToSelector:@selector(session:didChangeVideoSize:)]) {
                [delegate session:self didChangeVideoSize:CGSizeMake(width, height)];
            }
        });
    }
}

- (NSUInteger)droppedFrameCount {
    [_frameLock lock];
    NSUInteger value = _droppedFrames;
    [_frameLock unlock];
    return value;
}

- (BOOL)hardwareDecodeActive {
    [_videoLock lock];
    BOOL active = (_h264FormatDescription != NULL && !_h264Failed);
    [_videoLock unlock];
    return active;
}

- (void)sendConflictChoice:(NSString *)choice {
    NSString *picked = [choice isEqualToString:@"takeover"] ? @"takeover" : @"view";
    [self sendJSON:@{@"type": @"conflict_choice", @"choice": picked}];
}

- (void)sendPower:(NSString *)action delay:(NSInteger)delay {
    NSMutableDictionary *payload = [NSMutableDictionary dictionary];
    payload[@"type"] = @"power";
    payload[@"action"] = action ?: @"";
    if (delay > 0) {
        payload[@"delay"] = @(delay);
    }
    [self sendJSON:payload];
}

- (void)sendWol:(NSString *)mac {
    NSMutableDictionary *payload = [NSMutableDictionary dictionary];
    payload[@"type"] = @"wol";
    if (mac.length > 0) {
        payload[@"mac"] = mac;
    }
    [self sendJSON:payload];
}

- (void)sendJSON:(NSDictionary *)payload {
    NSURLSessionWebSocketTask *task = self.task;
    if (task == nil) {
        return;
    }
    if (self.state != LDSessionStateConnected && self.state != LDSessionStateAuthenticating && self.state != LDSessionStateConnecting) {
        return;
    }
    NSData *data = [NSJSONSerialization dataWithJSONObject:payload options:0 error:nil];
    if (data == nil) {
        return;
    }
    NSString *text = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
    if (text == nil) {
        return;
    }
    [task sendMessage:[[NSURLSessionWebSocketMessage alloc] initWithString:text] completionHandler:^(NSError *error) {
    }];
}

- (BOOL)sendJSONAndWait:(NSDictionary *)payload timeout:(NSTimeInterval)timeout {
    NSURLSessionWebSocketTask *task = self.task;
    if (task == nil || self.state != LDSessionStateConnected) {
        return NO;
    }
    NSData *data = [NSJSONSerialization dataWithJSONObject:payload options:0 error:nil];
    if (data == nil) {
        return NO;
    }
    NSString *text = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
    if (text == nil) {
        return NO;
    }
    dispatch_semaphore_t semaphore = dispatch_semaphore_create(0);
    __block BOOL ok = NO;
    [task sendMessage:[[NSURLSessionWebSocketMessage alloc] initWithString:text] completionHandler:^(NSError *error) {
        ok = (error == nil);
        dispatch_semaphore_signal(semaphore);
    }];
    dispatch_semaphore_wait(semaphore, dispatch_time(DISPATCH_TIME_NOW, (int64_t)(timeout * NSEC_PER_SEC)));
    return ok;
}

- (BOOL)sendDataAndWait:(NSData *)data timeout:(NSTimeInterval)timeout {
    NSURLSessionWebSocketTask *task = self.task;
    if (task == nil || self.state != LDSessionStateConnected) {
        return NO;
    }
    dispatch_semaphore_t semaphore = dispatch_semaphore_create(0);
    __block BOOL ok = NO;
    [task sendMessage:[[NSURLSessionWebSocketMessage alloc] initWithData:data] completionHandler:^(NSError *error) {
        ok = (error == nil);
        dispatch_semaphore_signal(semaphore);
    }];
    dispatch_semaphore_wait(semaphore, dispatch_time(DISPATCH_TIME_NOW, (int64_t)(timeout * NSEC_PER_SEC)));
    return ok;
}

- (BOOL)setFps:(NSInteger)fps {
    if (![[LanDeskSession fpsOptions] containsObject:@(fps)]) {
        return NO;
    }
    self.requestedFps = fps;
    LDHelloInfo *current = self.info;
    if (current != nil) {
        current.fps = fps;
    }
    [self sendJSON:@{
        @"type": @"set_fps",
        @"fps": @(fps),
    }];
    return YES;
}

- (void)sendMouseMove:(CGFloat)nx ny:(CGFloat)ny {
    [self sendJSON:@{
        @"type": @"mouse",
        @"action": @"move",
        @"x": @(ld_round5(nx)),
        @"y": @(ld_round5(ny)),
    }];
}

- (void)sendMouseMoveRelativeX:(CGFloat)dx y:(CGFloat)dy {
    [self sendJSON:@{
        @"type": @"mouse",
        @"action": @"move",
        @"relative": @YES,
        @"dx": @(ld_round5(dx)),
        @"dy": @(ld_round5(dy)),
    }];
}

- (void)sendMouseButton:(NSString *)action button:(NSString *)button x:(CGFloat)nx y:(CGFloat)ny {
    [self sendJSON:@{
        @"type": @"mouse",
        @"action": action ?: @"click",
        @"button": button ?: @"left",
        @"x": @(ld_round5(nx)),
        @"y": @(ld_round5(ny)),
    }];
}

- (void)sendMouseButtonRelative:(NSString *)action button:(NSString *)button {
    [self sendJSON:@{
        @"type": @"mouse",
        @"action": action ?: @"click",
        @"button": button ?: @"left",
        @"relative": @YES,
    }];
}

- (void)setGameMode:(BOOL)enabled {
    [self sendJSON:@{
        @"type": @"set_game_mode",
        @"enabled": @(enabled),
    }];
}

- (void)sendGamepadButtons:(NSDictionary<NSString *, NSNumber *> *)buttons axes:(NSDictionary<NSString *, NSNumber *> *)axes {
    [self sendJSON:@{
        @"type": @"gamepad",
        @"buttons": buttons ?: @{},
        @"axes": axes ?: @{},
    }];
}

- (void)sendPing {
    [self sendJSON:@{
        @"type": @"ping",
        @"t": @([[NSDate date] timeIntervalSince1970]),
    }];
}

- (void)setVideoQuality:(NSString *)quality {
    if (quality.length == 0) {
        return;
    }
    [self setVideo:@"quality" value:quality];
}

- (void)setVideo:(NSString *)key value:(id)value {
    if (key.length == 0 || value == nil) {
        return;
    }
    NSMutableDictionary *payload = [NSMutableDictionary dictionary];
    payload[@"type"] = @"set_video";
    payload[key] = value;
    [self sendJSON:payload];
    LDHelloInfo *current = self.info;
    if (current != nil) {
        if ([key isEqualToString:@"quality"]) current.quality = [value description];
        else if ([key isEqualToString:@"resolution"]) current.resolution = [value description];
        else if ([key isEqualToString:@"color_mode"]) current.colorMode = [value description];
        else if ([key isEqualToString:@"hardware"]) current.hardware = [value boolValue];
        else if ([key isEqualToString:@"bitrate_kbps"]) current.bitrateKbps = [value integerValue];
        else if ([key isEqualToString:@"custom_crf"]) current.customCrf = [value integerValue];
        else if ([key isEqualToString:@"codec"]) current.codec = [value description];
    }
    if ([key isEqualToString:@"codec"]) {
        NSString *codec = [value description];
        if ([codec isEqualToString:@"h264"]) {
            [_videoLock lock];
            _h264Failed = NO;
            _h264NeedKeyframe = YES;
            [_videoLock unlock];
            [self requestKeyframe];
        } else {
            [_videoLock lock];
            _h264Failed = YES;
            _h264NeedKeyframe = YES;
            [_videoLock unlock];
        }
    }
}

- (void)setMonitor:(NSInteger)monitor {
    [self sendJSON:@{
        @"type": @"set_monitor",
        @"monitor": @(monitor),
    }];
    LDHelloInfo *current = self.info;
    if (current != nil) {
        current.monitor = monitor;
    }
}

- (void)sendWheel:(NSInteger)delta {
    [self sendJSON:@{
        @"type": @"wheel",
        @"delta": @(delta),
    }];
}

- (void)sendKey:(NSString *)action key:(NSString *)key {
    if (key.length == 0) {
        return;
    }
    [self sendJSON:@{
        @"type": @"key",
        @"action": action ?: @"tap",
        @"key": key,
    }];
}

- (void)sendCombo:(NSArray<NSString *> *)keys {
    if (keys.count == 0) {
        return;
    }
    [self sendJSON:@{
        @"type": @"combo",
        @"keys": keys,
    }];
}

- (void)sendText:(NSString *)text {
    if (text.length == 0) {
        return;
    }
    if (text.length > kLDMaxTextLength) {
        text = [text substringToIndex:kLDMaxTextLength];
    }
    [self sendJSON:@{
        @"type": @"text",
        @"text": text,
    }];
}

- (void)sendClipboard:(NSString *)text {
    if (text.length == 0) {
        return;
    }
    if (text.length > kLDMaxClipboardLength) {
        text = [text substringToIndex:kLDMaxClipboardLength];
    }
    [self sendJSON:@{
        @"type": @"clipboard",
        @"text": text,
    }];
}

- (void)completeTransfer:(NSInteger)transferId result:(NSString *)result {
    [_fileCondition lock];
    if (transferId == _pendingTransferId && _pendingResult == nil) {
        _pendingResult = result;
        [_fileCondition broadcast];
    }
    [_fileCondition unlock];
}

- (void)failPendingTransfer:(NSString *)message {
    [_fileCondition lock];
    if (_pendingResult == nil) {
        _pendingResult = [@"error:" stringByAppendingString:message ?: @"连接已断开"];
        [_fileCondition broadcast];
    }
    [_fileCondition unlock];
}

- (void)beginTransfer:(NSInteger)transferId {
    [_fileCondition lock];
    _pendingTransferId = transferId;
    _pendingResult = nil;
    [_fileCondition unlock];
}

- (NSString *)waitForTransfer:(NSInteger)transferId timeout:(NSTimeInterval)timeout {
    [_fileCondition lock];
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:timeout];
    while (_pendingTransferId == transferId && _pendingResult == nil) {
        if (![_fileCondition waitUntilDate:deadline]) {
            break;
        }
    }
    NSString *result = (_pendingTransferId == transferId) ? _pendingResult : nil;
    [_fileCondition unlock];
    return result ?: @"error:等待电脑响应超时";
}

- (void)clearTransfer:(NSInteger)transferId {
    [_fileCondition lock];
    if (_pendingTransferId == transferId) {
        _pendingTransferId = -1;
        _pendingResult = nil;
    }
    [_fileCondition unlock];
}

- (void)postFileStarted:(NSString *)name size:(int64_t)size index:(NSInteger)index total:(NSInteger)total {
    dispatch_async(dispatch_get_main_queue(), ^{
        id<LDSessionDelegate> delegate = self.delegate;
        if ([delegate respondsToSelector:@selector(session:fileStarted:size:index:total:)]) {
            [delegate session:self fileStarted:name size:size index:index total:total];
        }
    });
}

- (void)postFileProgress:(NSString *)name sent:(int64_t)sent total:(int64_t)total index:(NSInteger)index totalFiles:(NSInteger)totalFiles {
    dispatch_async(dispatch_get_main_queue(), ^{
        id<LDSessionDelegate> delegate = self.delegate;
        if ([delegate respondsToSelector:@selector(session:fileProgress:sent:total:index:totalFiles:)]) {
            [delegate session:self fileProgress:name sent:sent total:total index:index totalFiles:totalFiles];
        }
    });
}

- (void)postFileDone:(NSString *)name index:(NSInteger)index total:(NSInteger)total {
    dispatch_async(dispatch_get_main_queue(), ^{
        id<LDSessionDelegate> delegate = self.delegate;
        if ([delegate respondsToSelector:@selector(session:fileDone:index:total:)]) {
            [delegate session:self fileDone:name index:index total:total];
        }
    });
}

- (void)postFileError:(NSString *)name message:(NSString *)message {
    dispatch_async(dispatch_get_main_queue(), ^{
        id<LDSessionDelegate> delegate = self.delegate;
        if ([delegate respondsToSelector:@selector(session:fileError:message:)]) {
            [delegate session:self fileError:name message:message];
        }
    });
}

- (void)sendFiles:(NSArray<NSURL *> *)urls {
    if (self.state != LDSessionStateConnected) {
        [self postFileError:@"" message:@"尚未连接电脑"];
        return;
    }
    LDHelloInfo *current = self.info;
    if (current != nil && ![current.mode isEqualToString:@"control"]) {
        [self postFileError:@"" message:@"当前为仅观看模式，无法发送文件"];
        return;
    }
    if (urls.count == 0) {
        [self postFileError:@"" message:@"没有选择文件"];
        return;
    }
    @synchronized (self) {
        if (_fileSending) {
            [self postFileError:@"" message:@"正在发送文件，请稍候"];
            return;
        }
        _fileSending = YES;
    }
    NSArray<NSURL *> *copied = [urls copy];
    dispatch_async(_fileQueue, ^{
        [self uploadFiles:copied];
    });
}

- (void)uploadFiles:(NSArray<NSURL *> *)urls {
    @try {
        NSString *batchId = [[[NSUUID UUID] UUIDString] stringByReplacingOccurrencesOfString:@"-" withString:@""];
        if (batchId.length > 16) {
            batchId = [batchId substringToIndex:16];
        }
        NSInteger total = (NSInteger)urls.count;
        NSInteger sentCount = 0;
        for (NSInteger i = 0; i < total; i++) {
            if (self.state != LDSessionStateConnected) {
                break;
            }
            NSURL *url = urls[i];
            NSString *name = url.lastPathComponent;
            if (name.length == 0) {
                name = @"file";
            }
            BOOL scoped = [url startAccessingSecurityScopedResource];
            int64_t size = -1;
            NSNumber *fileSize = nil;
            if ([url getResourceValue:&fileSize forKey:NSURLFileSizeKey error:nil] && fileSize != nil) {
                size = fileSize.longLongValue;
            }
            NSInteger index = i + 1;
            [self postFileStarted:name size:size index:index total:total];
            NSInteger transferId = _nextTransferId++ & 0x7FFFFFFF;
            if (transferId == 0) {
                transferId = _nextTransferId++ & 0x7FFFFFFF;
            }
            [self beginTransfer:transferId];
            BOOL accepted = NO;
            @try {
                NSDictionary *offer = @{
                    @"type": @"file_offer",
                    @"transfer_id": @(transferId),
                    @"name": name,
                    @"size": @(size),
                    @"batch_id": batchId,
                };
                if (![self sendJSONAndWait:offer timeout:10.0]) {
                    @throw [NSException exceptionWithName:@"LDConnection" reason:@"连接已断开" userInfo:nil];
                }
                NSString *result = [self waitForTransfer:transferId timeout:15.0];
                if (![result isEqualToString:@"accept"]) {
                    NSString *msg = [result hasPrefix:@"error:"] ? [result substringFromIndex:6] : @"电脑未接受文件";
                    [self postFileError:name message:msg];
                    [self sendJSON:@{@"type": @"file_cancel", @"transfer_id": @(transferId)}];
                    if (self.state != LDSessionStateConnected) {
                        break;
                    }
                    continue;
                }
                accepted = YES;
                NSFileHandle *handle = [NSFileHandle fileHandleForReadingAtPath:url.path];
                if (handle == nil) {
                    @throw [NSException exceptionWithName:@"LDFile" reason:@"无法读取文件" userInfo:nil];
                }
                int64_t sent = 0;
                CFAbsoluteTime lastEmit = 0;
                while (YES) {
                    if (self.state != LDSessionStateConnected) {
                        @throw [NSException exceptionWithName:@"LDConnection" reason:@"连接已断开" userInfo:nil];
                    }
                    NSData *chunk = nil;
                    @try {
                        chunk = [handle readDataOfLength:kLDFileChunkSize];
                    } @catch (NSException *exception) {
                        chunk = nil;
                    }
                    if (chunk.length == 0) {
                        break;
                    }
                    NSMutableData *packed = [NSMutableData dataWithCapacity:8 + chunk.length];
                    uint8_t header[8] = {'L', 'D', 'F', 'F', 0, 0, 0, 0};
                    ld_write_u32(header + 4, (uint32_t)transferId);
                    [packed appendBytes:header length:8];
                    [packed appendData:chunk];
                    if (![self sendDataAndWait:packed timeout:15.0]) {
                        @throw [NSException exceptionWithName:@"LDConnection" reason:@"连接已断开" userInfo:nil];
                    }
                    sent += (int64_t)chunk.length;
                    CFAbsoluteTime now = CFAbsoluteTimeGetCurrent();
                    if (now - lastEmit >= 0.15) {
                        lastEmit = now;
                        [self postFileProgress:name sent:sent total:size index:index totalFiles:total];
                    }
                }
                @try {
                    [handle closeFile];
                } @catch (NSException *exception) {
                }
                [self beginTransfer:transferId];
                if (![self sendJSONAndWait:@{@"type": @"file_end", @"transfer_id": @(transferId)} timeout:10.0]) {
                    @throw [NSException exceptionWithName:@"LDConnection" reason:@"连接已断开" userInfo:nil];
                }
                NSString *endResult = [self waitForTransfer:transferId timeout:60.0];
                if (![endResult isEqualToString:@"received"]) {
                    NSString *msg = [endResult hasPrefix:@"error:"] ? [endResult substringFromIndex:6] : @"电脑未确认接收";
                    [self postFileError:name message:msg];
                    continue;
                }
                sentCount++;
                [self postFileDone:name index:index total:total];
            } @catch (NSException *exception) {
                NSString *msg = exception.reason.length > 0 ? exception.reason : @"发送失败";
                [self postFileError:name message:msg];
                if (accepted) {
                    [self sendJSON:@{@"type": @"file_cancel", @"transfer_id": @(transferId)}];
                }
                if (self.state != LDSessionStateConnected) {
                    if (scoped) {
                        [url stopAccessingSecurityScopedResource];
                    }
                    break;
                }
            } @finally {
                [self clearTransfer:transferId];
                if (scoped) {
                    [url stopAccessingSecurityScopedResource];
                }
            }
        }
        if (sentCount > 0 && self.state == LDSessionStateConnected) {
            [self sendJSON:@{@"type": @"file_batch_end", @"batch_id": batchId}];
        }
    } @finally {
        @synchronized (self) {
            _fileSending = NO;
        }
    }
}

@end

@implementation LDDiscovery

+ (void)discoverWithCompletion:(void (^)(NSArray<NSDictionary *> *hosts))completion {
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        int sock = socket(AF_INET, SOCK_DGRAM, 0);
        if (sock < 0) {
            dispatch_async(dispatch_get_main_queue(), ^{
                completion(@[]);
            });
            return;
        }
        int yes = 1;
        setsockopt(sock, SOL_SOCKET, SO_BROADCAST, &yes, sizeof(yes));
        struct timeval tv = {0, 200000};
        setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
        struct sockaddr_in bindAddr;
        memset(&bindAddr, 0, sizeof(bindAddr));
        bindAddr.sin_family = AF_INET;
        bindAddr.sin_port = htons(0);
        bindAddr.sin_addr.s_addr = htonl(INADDR_ANY);
        bind(sock, (struct sockaddr *)&bindAddr, sizeof(bindAddr));

        NSMutableSet<NSString *> *targets = [NSMutableSet set];
        [targets addObject:@"255.255.255.255"];
        [targets addObject:@"127.0.0.1"];
        struct ifaddrs *interfaces = NULL;
        if (getifaddrs(&interfaces) == 0) {
            for (struct ifaddrs *ifa = interfaces; ifa != NULL; ifa = ifa->ifa_next) {
                if (ifa->ifa_addr == NULL || ifa->ifa_addr->sa_family != AF_INET) {
                    continue;
                }
                if ((ifa->ifa_flags & IFF_UP) == 0) {
                    continue;
                }
                if (ifa->ifa_broadaddr != NULL) {
                    struct sockaddr_in *broadcast = (struct sockaddr_in *)ifa->ifa_broadaddr;
                    char buf[INET_ADDRSTRLEN];
                    if (inet_ntop(AF_INET, &broadcast->sin_addr, buf, sizeof(buf)) != NULL) {
                        [targets addObject:[NSString stringWithUTF8String:buf]];
                    }
                }
            }
            freeifaddrs(interfaces);
        }
        const char *probe = "LANDESK_DISCOVER_V1";
        size_t probeLength = strlen(probe);
        NSMutableDictionary<NSString *, NSDictionary *> *found = [NSMutableDictionary dictionary];
        CFAbsoluteTime deadline = CFAbsoluteTimeGetCurrent() + 1.4;
        CFAbsoluteTime nextProbe = 0;
        while (CFAbsoluteTimeGetCurrent() < deadline) {
            CFAbsoluteTime now = CFAbsoluteTimeGetCurrent();
            if (now >= nextProbe) {
                for (NSString *target in targets) {
                    struct sockaddr_in addr;
                    memset(&addr, 0, sizeof(addr));
                    addr.sin_family = AF_INET;
                    addr.sin_port = htons(kLDDiscoveryPort);
                    if (inet_pton(AF_INET, target.UTF8String, &addr.sin_addr) == 1) {
                        sendto(sock, probe, probeLength, 0, (struct sockaddr *)&addr, sizeof(addr));
                    }
                }
                nextProbe = now + 0.4;
            }
            char buffer[4096];
            struct sockaddr_in from;
            socklen_t fromLength = sizeof(from);
            ssize_t length = recvfrom(sock, buffer, sizeof(buffer), 0, (struct sockaddr *)&from, &fromLength);
            if (length <= 0) {
                continue;
            }
            NSData *data = [NSData dataWithBytes:buffer length:(NSUInteger)length];
            id object = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
            if (![object isKindOfClass:NSDictionary.class]) {
                continue;
            }
            NSDictionary *info = object;
            if (![ld_string(info[@"magic"], @"") isEqualToString:kLDDiscoveryMagic]) {
                continue;
            }
            NSNumber *port = [info[@"port"] isKindOfClass:NSNumber.class] ? info[@"port"] : nil;
            if (port == nil) {
                continue;
            }
            char ipBuffer[INET_ADDRSTRLEN];
            if (inet_ntop(AF_INET, &from.sin_addr, ipBuffer, sizeof(ipBuffer)) == NULL) {
                continue;
            }
            NSString *ip = [NSString stringWithUTF8String:ipBuffer];
            NSString *key = [NSString stringWithFormat:@"%@:%@", ip, port];
            found[key] = @{
                @"name": ld_string(info[@"name"], @"Windows-PC"),
                @"ip": ip,
                @"port": port,
                @"screen_w": @(ld_int(info[@"screen_w"], 0)),
                @"screen_h": @(ld_int(info[@"screen_h"], 0)),
                @"allow_control": @(ld_bool(info[@"allow_control"], YES)),
                @"version": ld_string(info[@"version"], @""),
            };
        }
        close(sock);
        NSArray<NSDictionary *> *hosts = [found.allValues sortedArrayUsingComparator:^NSComparisonResult(NSDictionary *a, NSDictionary *b) {
            NSComparisonResult result = [a[@"name"] caseInsensitiveCompare:b[@"name"]];
            if (result != NSOrderedSame) {
                return result;
            }
            return [a[@"ip"] compare:b[@"ip"]];
        }];
        dispatch_async(dispatch_get_main_queue(), ^{
            completion(hosts);
        });
    });
}

@end
