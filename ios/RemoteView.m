#import "RemoteView.h"
#import <math.h>

static const CGFloat kLDMinZoom = 1.0;
static const CGFloat kLDMaxZoom = 4.0;
static const CGFloat kLDZoomStep = 1.25;

@interface RemoteView ()
@property(nonatomic, strong, nullable) UIImage *image;
@property(nonatomic, strong) UIImageView *imageView;
@property(nonatomic, strong) CAShapeLayer *cursorLayer;
@property(nonatomic, assign, readwrite) BOOL videoActive;
@property(nonatomic, assign) CGSize videoSize;
@property(nonatomic, assign, readwrite) BOOL fullscreen;
@property(nonatomic, assign) CGRect baseRect;
@property(nonatomic, assign) CGRect displayRect;
@property(nonatomic, assign) CGFloat zoom;
@property(nonatomic, assign) CGFloat centerX;
@property(nonatomic, assign) CGFloat centerY;
@property(nonatomic, strong, nullable) NSTimer *longPressTimer;
@property(nonatomic, strong, nullable) NSTimer *twoLongPressTimer;
@property(nonatomic, assign) CGPoint singleStart;
@property(nonatomic, assign) CGPoint singleLast;
@property(nonatomic, assign) BOOL singleMoved;
@property(nonatomic, assign) BOOL singleLongFired;
@property(nonatomic, assign) BOOL singleDownSent;
@property(nonatomic, assign) BOOL singleActive;
@property(nonatomic, assign) BOOL dragCandidate;
@property(nonatomic, assign) CFAbsoluteTime lastTapTime;
@property(nonatomic, assign) CGPoint lastTapPoint;
@property(nonatomic, assign) BOOL twoActive;
@property(nonatomic, assign) CGPoint twoStartMid;
@property(nonatomic, assign) CGPoint twoLastMid;
@property(nonatomic, assign) CGFloat twoStartDist;
@property(nonatomic, assign) CFAbsoluteTime twoStartTime;
@property(nonatomic, assign) BOOL twoMoved;
@property(nonatomic, assign) BOOL twoLongFired;
@property(nonatomic, assign) BOOL twoDownSent;
@property(nonatomic, assign) NSInteger twoMode;
@property(nonatomic, assign) BOOL threeActive;
@property(nonatomic, assign) CGFloat threeStartY;
@property(nonatomic, assign) CGFloat threeLastY;
@property(nonatomic, assign) BOOL threeMoved;
@property(nonatomic, assign) BOOL ignoreUntilUp;
@property(nonatomic, assign) CGFloat pinchStartZoom;
@property(nonatomic, assign) CGFloat pinchAnchorX;
@property(nonatomic, assign) CGFloat pinchAnchorY;
@property(nonatomic, assign) CGFloat scrollAccum;
@property(nonatomic, assign) BOOL absoluteActive;
@property(nonatomic, assign) BOOL absoluteMoved;
@property(nonatomic, assign) BOOL absoluteTwoActive;
@property(nonatomic, assign) BOOL absoluteTwoMoved;
@property(nonatomic, assign) CGPoint absoluteStart;
@property(nonatomic, assign) CGPoint absoluteTwoStart;
@property(nonatomic, assign) CGFloat absoluteScrollAccum;
@end

@implementation RemoteView

@synthesize cursorX = _cursorX;
@synthesize cursorY = _cursorY;
@synthesize zoom = _zoom;

- (instancetype)initWithFrame:(CGRect)frame {
    self = [super initWithFrame:frame];
    if (self) {
        self.backgroundColor = [UIColor clearColor];
        self.layer.backgroundColor = [UIColor clearColor].CGColor;
        self.layer.opaque = NO;
        self.multipleTouchEnabled = YES;
        self.opaque = NO;
        self.contentMode = UIViewContentModeRedraw;
        _cursorX = 0.5;
        _cursorY = 0.5;
        _cursorVisible = YES;
        _cursorRelative = NO;
        _pointerMode = YES;
        _zoom = 1.0;
        self.centerX = 0.5;
        self.centerY = 0.5;
        self.imageView = [[UIImageView alloc] initWithFrame:CGRectZero];
        self.imageView.contentMode = UIViewContentModeScaleAspectFit;
        self.imageView.backgroundColor = [UIColor clearColor];
        self.imageView.userInteractionEnabled = NO;
        self.imageView.clipsToBounds = YES;
        [self addSubview:self.imageView];
        self.cursorLayer = [CAShapeLayer layer];
        self.cursorLayer.fillColor = [UIColor colorWithWhite:1.0 alpha:0.95].CGColor;
        self.cursorLayer.strokeColor = [UIColor colorWithWhite:0.0 alpha:0.65].CGColor;
        self.cursorLayer.lineWidth = 1.0;
        self.cursorLayer.lineJoin = kCALineJoinRound;
        [self.layer addSublayer:self.cursorLayer];
    }
    return self;
}

- (void)dealloc {
    [_longPressTimer invalidate];
    [_twoLongPressTimer invalidate];
}

- (void)setCursorX:(CGFloat)x {
    _cursorX = MAX(0.0, MIN(1.0, x));
    [self ensureCursorVisible];
    [self setNeedsDisplay];
}

- (void)setCursorY:(CGFloat)y {
    _cursorY = MAX(0.0, MIN(1.0, y));
    [self ensureCursorVisible];
    [self setNeedsDisplay];
}

- (void)setFrameImage:(UIImage *)image {
    self.videoActive = NO;
    self.image = image;
    self.imageView.image = image;
    self.imageView.hidden = (image == nil);
    [self recomputeLayout];
    [self updateCursorLayer];
    [self setNeedsDisplay];
}

- (void)setVideoActive:(BOOL)active size:(CGSize)size {
    if (!active || size.width <= 0 || size.height <= 0) {
        self.videoActive = NO;
        self.videoSize = CGSizeZero;
        self.imageView.hidden = NO;
        [self recomputeLayout];
        [self updateCursorLayer];
        [self setNeedsDisplay];
        return;
    }
    self.videoActive = YES;
    self.videoSize = size;
    self.image = nil;
    self.imageView.image = nil;
    self.imageView.hidden = YES;
    [self recomputeLayout];
    [self updateCursorLayer];
    [self setNeedsDisplay];
}

- (void)setFullscreen:(BOOL)fullscreen {
    if (_fullscreen == fullscreen) {
        return;
    }
    _fullscreen = fullscreen;
    [self recomputeLayout];
    [self ensureCursorVisible];
    [self setNeedsDisplay];
}

- (void)layoutSubviews {
    [super layoutSubviews];
    [self recomputeLayout];
    self.imageView.frame = self.displayRect;
    [self updateCursorLayer];
    [self setNeedsDisplay];
}

- (void)recomputeLayout {
    CGSize imageSize = CGSizeZero;
    if (self.videoActive && self.videoSize.width > 0 && self.videoSize.height > 0) {
        imageSize = self.videoSize;
    } else if (self.image != nil) {
        imageSize = self.image.size;
    }
    if (imageSize.width <= 0 || imageSize.height <= 0 || self.bounds.size.width <= 0 || self.bounds.size.height <= 0) {
        self.baseRect = CGRectZero;
        self.displayRect = CGRectZero;
        return;
    }
    CGFloat scaleX = self.bounds.size.width / imageSize.width;
    CGFloat scaleY = self.bounds.size.height / imageSize.height;
    CGFloat scale = self.fullscreen ? MAX(scaleX, scaleY) : MIN(scaleX, scaleY);
    CGFloat drawWidth = imageSize.width * scale;
    CGFloat drawHeight = imageSize.height * scale;
    self.baseRect = CGRectMake((self.bounds.size.width - drawWidth) / 2.0,
                               (self.bounds.size.height - drawHeight) / 2.0,
                               drawWidth,
                               drawHeight);
    [self updateDisplayRect];
}

- (void)clampCenter {
    if (CGRectIsEmpty(self.baseRect) || self.bounds.size.width <= 0 || self.bounds.size.height <= 0) {
        return;
    }
    CGFloat visibleW = self.bounds.size.width / (self.baseRect.size.width * self.zoom);
    CGFloat visibleH = self.bounds.size.height / (self.baseRect.size.height * self.zoom);
    CGFloat halfW = MIN(0.5, visibleW / 2.0);
    CGFloat halfH = MIN(0.5, visibleH / 2.0);
    self.centerX = MAX(halfW, MIN(1.0 - halfW, self.centerX));
    self.centerY = MAX(halfH, MIN(1.0 - halfH, self.centerY));
}

- (void)updateDisplayRect {
    if (CGRectIsEmpty(self.baseRect)) {
        self.displayRect = CGRectZero;
        return;
    }
    CGFloat width = self.baseRect.size.width * self.zoom;
    CGFloat height = self.baseRect.size.height * self.zoom;
    CGFloat left = self.bounds.size.width / 2.0 - self.centerX * width;
    CGFloat top = self.bounds.size.height / 2.0 - self.centerY * height;
    self.displayRect = CGRectMake(left, top, width, height);
    self.imageView.frame = self.displayRect;
    [self updateCursorLayer];
}

- (void)ensureCursorVisible {
    if ((!self.fullscreen && self.zoom <= 1.001) || CGRectIsEmpty(self.baseRect) || CGRectIsEmpty(self.displayRect) || self.bounds.size.width <= 0 || self.bounds.size.height <= 0) {
        return;
    }
    CGFloat margin = MAX(24.0, MIN(self.bounds.size.width, self.bounds.size.height) * 0.08);
    CGFloat sx = self.displayRect.origin.x + self.cursorX * self.displayRect.size.width;
    CGFloat sy = self.displayRect.origin.y + self.cursorY * self.displayRect.size.height;
    CGFloat width = self.baseRect.size.width * self.zoom;
    CGFloat height = self.baseRect.size.height * self.zoom;
    BOOL changed = NO;
    if (sx < margin) {
        self.centerX -= (margin - sx) / width;
        changed = YES;
    } else if (sx > self.bounds.size.width - margin) {
        self.centerX += (sx - (self.bounds.size.width - margin)) / width;
        changed = YES;
    }
    if (sy < margin) {
        self.centerY -= (margin - sy) / height;
        changed = YES;
    } else if (sy > self.bounds.size.height - margin) {
        self.centerY += (sy - (self.bounds.size.height - margin)) / height;
        changed = YES;
    }
    if (changed) {
        [self clampCenter];
        [self updateDisplayRect];
    }
}

- (void)setZoomValue:(CGFloat)value {
    CGFloat next = MAX(kLDMinZoom, MIN(kLDMaxZoom, value));
    if (next <= 1.001) {
        _zoom = 1.0;
        self.centerX = 0.5;
        self.centerY = 0.5;
    } else {
        _zoom = next;
        [self clampCenter];
    }
    [self updateDisplayRect];
    [self ensureCursorVisible];
    [self setNeedsDisplay];
}

- (void)zoomIn {
    [self setZoomValue:self.zoom * kLDZoomStep];
}

- (void)zoomOut {
    [self setZoomValue:self.zoom / kLDZoomStep];
}

- (void)resetZoom {
    [self setZoomValue:1.0];
}

- (void)drawRect:(CGRect)rect {
    CGContextRef context = UIGraphicsGetCurrentContext();
    if (self.videoActive) {
        CGContextClearRect(context, self.bounds);
    } else {
        CGContextSetFillColorWithColor(context, [UIColor blackColor].CGColor);
        CGContextFillRect(context, rect);
    }
    if (CGRectIsEmpty(self.baseRect)) {
        [self recomputeLayout];
    }
    [self updateCursorLayer];
}

- (void)updateCursorLayer {
    self.cursorLayer.frame = self.bounds;
    if (!self.pointerMode || CGRectIsEmpty(self.displayRect) || (self.imageView.hidden && !self.videoActive)) {
        self.cursorLayer.hidden = YES;
        self.cursorLayer.path = NULL;
        return;
    }
    CGFloat px = self.displayRect.origin.x + self.cursorX * self.displayRect.size.width;
    CGFloat py = self.displayRect.origin.y + self.cursorY * self.displayRect.size.height;
    if (px < -14.0 || px > self.bounds.size.width + 14.0 || py < -14.0 || py > self.bounds.size.height + 14.0) {
        self.cursorLayer.hidden = YES;
        self.cursorLayer.path = NULL;
        return;
    }
    UIBezierPath *arrow = [UIBezierPath bezierPath];
    [arrow moveToPoint:CGPointMake(px, py)];
    [arrow addLineToPoint:CGPointMake(px, py + 17.0)];
    [arrow addLineToPoint:CGPointMake(px + 4.5, py + 13.0)];
    [arrow addLineToPoint:CGPointMake(px + 7.5, py + 20.0)];
    [arrow addLineToPoint:CGPointMake(px + 10.2, py + 19.0)];
    [arrow addLineToPoint:CGPointMake(px + 7.2, py + 12.0)];
    [arrow addLineToPoint:CGPointMake(px + 13.0, py + 12.0)];
    [arrow closePath];
    self.cursorLayer.hidden = NO;
    self.cursorLayer.path = arrow.CGPath;
}

- (void)setPointerMode:(BOOL)pointerMode {
    _pointerMode = pointerMode;
    [self setNeedsDisplay];
}

- (void)drawCursorInContext:(CGContextRef)context {
    if (CGRectIsEmpty(self.displayRect)) {
        return;
    }
    CGFloat px = self.displayRect.origin.x + self.cursorX * self.displayRect.size.width;
    CGFloat py = self.displayRect.origin.y + self.cursorY * self.displayRect.size.height;
    if (px < -14.0 || px > self.bounds.size.width + 14.0 || py < -14.0 || py > self.bounds.size.height + 14.0) {
        return;
    }
    CGFloat s = 1.0;
    UIBezierPath *arrow = [UIBezierPath bezierPath];
    [arrow moveToPoint:CGPointMake(px, py)];
    [arrow addLineToPoint:CGPointMake(px, py + 17.0 * s)];
    [arrow addLineToPoint:CGPointMake(px + 4.5 * s, py + 13.0 * s)];
    [arrow addLineToPoint:CGPointMake(px + 7.5 * s, py + 20.0 * s)];
    [arrow addLineToPoint:CGPointMake(px + 10.2 * s, py + 19.0 * s)];
    [arrow addLineToPoint:CGPointMake(px + 7.2 * s, py + 12.0 * s)];
    [arrow addLineToPoint:CGPointMake(px + 13.0 * s, py + 12.0 * s)];
    [arrow closePath];
    arrow.lineJoinStyle = kCGLineJoinRound;
    [[UIColor colorWithWhite:1.0 alpha:0.95] setFill];
    [arrow fill];
    [[UIColor colorWithWhite:0.06 alpha:0.85] setStroke];
    arrow.lineWidth = 1.5;
    [arrow stroke];
}

- (void)cancelLongPress {
    [self.longPressTimer invalidate];
    self.longPressTimer = nil;
    [self.twoLongPressTimer invalidate];
    self.twoLongPressTimer = nil;
}

- (void)resetGestureState {
    self.absoluteActive = NO;
    self.absoluteMoved = NO;
    self.absoluteTwoActive = NO;
    self.absoluteTwoMoved = NO;
    [self cancelLongPress];
    self.singleActive = NO;
    self.twoActive = NO;
    self.threeActive = NO;
    self.ignoreUntilUp = NO;
    self.singleMoved = NO;
    self.singleLongFired = NO;
    self.singleDownSent = NO;
    self.dragCandidate = NO;
    self.twoMoved = NO;
    self.twoLongFired = NO;
    self.twoDownSent = NO;
    self.twoMode = 0;
    self.threeMoved = NO;
    self.scrollAccum = 0;
}

- (NSArray<UITouch *> *)activeTouchesForEvent:(UIEvent *)event {
    NSMutableArray<UITouch *> *active = [NSMutableArray array];
    for (UITouch *touch in event.allTouches) {
        if (touch.phase == UITouchPhaseBegan || touch.phase == UITouchPhaseMoved || touch.phase == UITouchPhaseStationary) {
            [active addObject:touch];
        }
    }
    return active;
}

- (CGFloat)averageYForTouches:(NSArray<UITouch *> *)touches count:(NSUInteger)count {
    CGFloat sum = 0.0;
    NSUInteger used = 0;
    for (NSUInteger i = 0; i < touches.count && used < count; i++) {
        sum += [touches[i] locationInView:self].y;
        used++;
    }
    return used > 0 ? sum / (CGFloat)used : 0.0;
}

- (void)longPressFired:(NSTimer *)timer {
    self.longPressTimer = nil;
    if (!self.controlEnabled || !self.singleActive || self.singleMoved || self.singleLongFired || self.singleDownSent) {
        return;
    }
    self.singleLongFired = YES;
    self.singleDownSent = YES;
    id<RemoteViewDelegate> delegate = self.delegate;
    if ([delegate respondsToSelector:@selector(remoteView:didBeginDragAtX:y:)]) {
        [delegate remoteView:self didBeginDragAtX:self.cursorX y:self.cursorY];
    }
}

- (void)twoLongPressFired:(NSTimer *)timer {
    self.twoLongPressTimer = nil;
    if (!self.controlEnabled || !self.twoActive || self.twoMoved || self.twoLongFired || self.twoDownSent) {
        return;
    }
    self.twoLongFired = YES;
    self.twoDownSent = YES;
    id<RemoteViewDelegate> delegate = self.delegate;
    if ([delegate respondsToSelector:@selector(remoteView:didRightMouseDownAtX:y:)]) {
        [delegate remoteView:self didRightMouseDownAtX:self.cursorX y:self.cursorY];
    }
}

- (void)beginTwoFingerWithTouches:(NSArray<UITouch *> *)active {
    [self cancelLongPress];
    if (self.singleDownSent) {
        self.singleDownSent = NO;
        id<RemoteViewDelegate> delegate = self.delegate;
        if ([delegate respondsToSelector:@selector(remoteView:didEndDragAtX:y:)]) {
            [delegate remoteView:self didEndDragAtX:self.cursorX y:self.cursorY];
        }
    }
    self.singleActive = NO;
    self.singleMoved = YES;
    self.singleLongFired = YES;
    self.twoActive = YES;
    self.twoMoved = NO;
    self.twoLongFired = NO;
    self.twoDownSent = NO;
    self.twoMode = 0;
    self.scrollAccum = 0;
    CGPoint a = [active[0] locationInView:self];
    CGPoint b = [active[1] locationInView:self];
    self.twoStartMid = CGPointMake((a.x + b.x) / 2.0, (a.y + b.y) / 2.0);
    self.twoLastMid = self.twoStartMid;
    self.twoStartDist = MAX(1.0, hypot(a.x - b.x, a.y - b.y));
    self.twoStartTime = CFAbsoluteTimeGetCurrent();
    self.pinchStartZoom = self.zoom;
    if (!CGRectIsEmpty(self.baseRect)) {
        self.pinchAnchorX = MAX(0.0, MIN(1.0, self.centerX + (self.twoStartMid.x - self.bounds.size.width / 2.0) / (self.baseRect.size.width * self.zoom)));
        self.pinchAnchorY = MAX(0.0, MIN(1.0, self.centerY + (self.twoStartMid.y - self.bounds.size.height / 2.0) / (self.baseRect.size.height * self.zoom)));
    } else {
        self.pinchAnchorX = self.centerX;
        self.pinchAnchorY = self.centerY;
    }
    if (self.controlEnabled) {
        self.twoLongPressTimer = [NSTimer scheduledTimerWithTimeInterval:0.5 target:self selector:@selector(twoLongPressFired:) userInfo:nil repeats:NO];
    }
}

- (void)beginThreeFingerWithTouches:(NSArray<UITouch *> *)active {
    [self cancelLongPress];
    if (self.singleDownSent) {
        self.singleDownSent = NO;
        id<RemoteViewDelegate> delegate = self.delegate;
        if ([delegate respondsToSelector:@selector(remoteView:didEndDragAtX:y:)]) {
            [delegate remoteView:self didEndDragAtX:self.cursorX y:self.cursorY];
        }
    }
    if (self.twoDownSent) {
        self.twoDownSent = NO;
        id<RemoteViewDelegate> delegate = self.delegate;
        if ([delegate respondsToSelector:@selector(remoteView:didRightMouseUpAtX:y:)]) {
            [delegate remoteView:self didRightMouseUpAtX:self.cursorX y:self.cursorY];
        }
    }
    self.singleActive = NO;
    self.singleMoved = YES;
    self.singleLongFired = YES;
    self.twoActive = NO;
    self.twoMoved = YES;
    self.twoLongFired = YES;
    self.threeActive = YES;
    self.threeMoved = NO;
    self.scrollAccum = 0;
    self.threeStartY = [self averageYForTouches:active count:3];
    self.threeLastY = self.threeStartY;
    self.ignoreUntilUp = YES;
}

- (void)updateAbsoluteCursor:(CGPoint)point {
    CGRect rect = CGRectIsEmpty(self.displayRect) ? self.bounds : self.displayRect;
    if (rect.size.width <= 0.0 || rect.size.height <= 0.0) {
        return;
    }
    CGFloat nx = MAX(0.0, MIN(1.0, (point.x - rect.origin.x) / rect.size.width));
    CGFloat ny = MAX(0.0, MIN(1.0, (point.y - rect.origin.y) / rect.size.height));
    self.cursorX = nx;
    self.cursorY = ny;
    if (self.controlEnabled) {
        id<RemoteViewDelegate> delegate = self.delegate;
        if ([delegate respondsToSelector:@selector(remoteView:didMoveDragToX:y:)]) {
            [delegate remoteView:self didMoveDragToX:nx y:ny];
        }
    }
}

- (void)touchesBegan:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    NSArray<UITouch *> *active = [self activeTouchesForEvent:event];
    if (!self.pointerMode) {
        [self cancelLongPress];
        if (active.count == 1) {
            self.absoluteActive = YES;
            self.absoluteMoved = NO;
            self.absoluteTwoActive = NO;
            self.absoluteStart = [active[0] locationInView:self];
            [self updateAbsoluteCursor:self.absoluteStart];
            return;
        }
        if (active.count == 2) {
            self.absoluteTwoActive = YES;
            self.absoluteTwoMoved = NO;
            self.absoluteActive = NO;
            CGPoint a = [active[0] locationInView:self];
            CGPoint b = [active[1] locationInView:self];
            self.absoluteTwoStart = CGPointMake((a.x + b.x) / 2.0, (a.y + b.y) / 2.0);
            self.absoluteScrollAccum = 0.0;
            return;
        }
        return;
    }
    if (active.count == 1) {
        self.ignoreUntilUp = NO;
        self.threeActive = NO;
        self.twoActive = NO;
        self.singleActive = YES;
        UITouch *touch = active[0];
        self.singleStart = [touch locationInView:self];
        self.singleLast = self.singleStart;
        self.singleMoved = NO;
        self.singleLongFired = NO;
        self.singleDownSent = NO;
        CFAbsoluteTime now = CFAbsoluteTimeGetCurrent();
        CGFloat tapDx = self.singleStart.x - self.lastTapPoint.x;
        CGFloat tapDy = self.singleStart.y - self.lastTapPoint.y;
        self.dragCandidate = self.controlEnabled && (now - self.lastTapTime < 0.32) && (tapDx * tapDx + tapDy * tapDy) < 400.0;
        [self cancelLongPress];
        if (self.controlEnabled) {
            self.longPressTimer = [NSTimer scheduledTimerWithTimeInterval:0.5 target:self selector:@selector(longPressFired:) userInfo:nil repeats:NO];
        }
    } else if (active.count == 2) {
        [self beginTwoFingerWithTouches:active];
    } else if (active.count >= 3) {
        [self beginThreeFingerWithTouches:active];
    }
}

- (void)touchesMoved:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    NSArray<UITouch *> *active = [self activeTouchesForEvent:event];
    if (!self.pointerMode) {
        if (self.absoluteActive && active.count == 1) {
            CGPoint point = [active[0] locationInView:self];
            CGFloat dx = point.x - self.absoluteStart.x;
            CGFloat dy = point.y - self.absoluteStart.y;
            if (dx * dx + dy * dy > 16.0) {
                self.absoluteMoved = YES;
            }
            [self updateAbsoluteCursor:point];
            return;
        }
        if (self.absoluteTwoActive && active.count == 2) {
            CGPoint a = [active[0] locationInView:self];
            CGPoint b = [active[1] locationInView:self];
            CGPoint mid = CGPointMake((a.x + b.x) / 2.0, (a.y + b.y) / 2.0);
            CGFloat dx = mid.x - self.absoluteTwoStart.x;
            CGFloat dy = mid.y - self.absoluteTwoStart.y;
            if (dx * dx + dy * dy > 64.0) {
                self.absoluteTwoMoved = YES;
            }
            if (self.absoluteTwoMoved && self.controlEnabled) {
                self.absoluteScrollAccum += (mid.y - self.absoluteTwoStart.y);
                self.absoluteTwoStart = mid;
                while (self.absoluteScrollAccum > 40.0) {
                    self.absoluteScrollAccum -= 40.0;
                    id<RemoteViewDelegate> delegate = self.delegate;
                    if ([delegate respondsToSelector:@selector(remoteView:didScrollWheel:)]) {
                        [delegate remoteView:self didScrollWheel:120];
                    }
                }
                while (self.absoluteScrollAccum < -40.0) {
                    self.absoluteScrollAccum += 40.0;
                    id<RemoteViewDelegate> delegate = self.delegate;
                    if ([delegate respondsToSelector:@selector(remoteView:didScrollWheel:)]) {
                        [delegate remoteView:self didScrollWheel:-120];
                    }
                }
            }
            return;
        }
        return;
    }
    if (self.threeActive && active.count >= 3) {
        CGFloat avgY = [self averageYForTouches:active count:3];
        CGFloat dy = avgY - self.threeLastY;
        self.threeLastY = avgY;
        if (fabs(avgY - self.threeStartY) > 8.0) {
            self.threeMoved = YES;
        }
        if (self.controlEnabled) {
            self.scrollAccum += dy;
            id<RemoteViewDelegate> delegate = self.delegate;
            while (self.scrollAccum > 40.0) {
                self.scrollAccum -= 40.0;
                if ([delegate respondsToSelector:@selector(remoteView:didScrollWheel:)]) {
                    [delegate remoteView:self didScrollWheel:120];
                }
            }
            while (self.scrollAccum < -40.0) {
                self.scrollAccum += 40.0;
                if ([delegate respondsToSelector:@selector(remoteView:didScrollWheel:)]) {
                    [delegate remoteView:self didScrollWheel:-120];
                }
            }
        }
        return;
    }
    if (self.twoActive && active.count == 2) {
        if (self.twoLongFired) {
            return;
        }
        CGPoint a = [active[0] locationInView:self];
        CGPoint b = [active[1] locationInView:self];
        CGPoint mid = CGPointMake((a.x + b.x) / 2.0, (a.y + b.y) / 2.0);
        CGFloat dist = MAX(1.0, hypot(a.x - b.x, a.y - b.y));
        CGFloat dx = mid.x - self.twoLastMid.x;
        CGFloat dy = mid.y - self.twoLastMid.y;
        if (self.twoMode == 0) {
            CGFloat distDelta = fabs(dist - self.twoStartDist);
            CGFloat midMove = hypot(mid.x - self.twoStartMid.x, mid.y - self.twoStartMid.y);
            CGFloat ratio = dist / self.twoStartDist;
            if (distDelta > 12.0 && (ratio > 1.08 || ratio < 0.92)) {
                self.twoMode = 2;
                [self cancelLongPress];
            } else if (midMove > 8.0) {
                self.twoMode = (self.zoom > 1.01 || self.fullscreen) ? 3 : 4;
                [self cancelLongPress];
            }
        }
        if (self.twoMode == 2) {
            if (!CGRectIsEmpty(self.baseRect)) {
                self.zoom = MAX(kLDMinZoom, MIN(kLDMaxZoom, self.pinchStartZoom * (dist / self.twoStartDist)));
                self.centerX = self.pinchAnchorX - (mid.x - self.bounds.size.width / 2.0) / (self.baseRect.size.width * self.zoom);
                self.centerY = self.pinchAnchorY - (mid.y - self.bounds.size.height / 2.0) / (self.baseRect.size.height * self.zoom);
                [self clampCenter];
                [self updateDisplayRect];
                [self setNeedsDisplay];
            }
            self.twoMoved = YES;
        } else if (self.twoMode == 3) {
            if (!CGRectIsEmpty(self.baseRect)) {
                self.centerX -= dx / (self.baseRect.size.width * self.zoom);
                self.centerY -= dy / (self.baseRect.size.height * self.zoom);
                [self clampCenter];
                [self updateDisplayRect];
                [self setNeedsDisplay];
            }
            self.twoMoved = YES;
        } else if (self.twoMode == 4) {
            self.twoMoved = YES;
        }
        self.twoLastMid = mid;
        return;
    }
    if (self.singleActive && active.count == 1) {
        UITouch *touch = active[0];
        CGPoint point = [touch locationInView:self];
        CGFloat dx = point.x - self.singleLast.x;
        CGFloat dy = point.y - self.singleLast.y;
        self.singleLast = point;
        CGFloat totalDx = point.x - self.singleStart.x;
        CGFloat totalDy = point.y - self.singleStart.y;
        if (self.singleLongFired) {
            if (self.singleDownSent && self.controlEnabled) {
                CGFloat sensitivity = 1.25;
                id<RemoteViewDelegate> delegate = self.delegate;
                CGFloat width = CGRectIsEmpty(self.displayRect) ? self.bounds.size.width : self.displayRect.size.width;
                CGFloat height = CGRectIsEmpty(self.displayRect) ? self.bounds.size.height : self.displayRect.size.height;
                if (self.cursorRelative) {
                    if ([delegate respondsToSelector:@selector(remoteView:didMoveRelativeX:y:)]) {
                        [delegate remoteView:self didMoveRelativeX:dx * sensitivity y:dy * sensitivity];
                    }
                }
                CGFloat nx = MAX(0.0, MIN(1.0, self.cursorX + dx * sensitivity / MAX(1.0, width)));
                CGFloat ny = MAX(0.0, MIN(1.0, self.cursorY + dy * sensitivity / MAX(1.0, height)));
                self.cursorX = nx;
                self.cursorY = ny;
                if (!self.cursorRelative && [delegate respondsToSelector:@selector(remoteView:didMoveDragToX:y:)]) {
                    [delegate remoteView:self didMoveDragToX:nx y:ny];
                }
            }
            return;
        }
        if (!self.singleMoved && (totalDx * totalDx + totalDy * totalDy) > 4.0) {
            self.singleMoved = YES;
            [self cancelLongPress];
        }
        if (!self.controlEnabled) {
            if (self.singleMoved && (self.zoom > 1.01 || self.fullscreen) && !CGRectIsEmpty(self.baseRect)) {
                self.centerX -= dx / (self.baseRect.size.width * self.zoom);
                self.centerY -= dy / (self.baseRect.size.height * self.zoom);
                [self clampCenter];
                [self updateDisplayRect];
                [self setNeedsDisplay];
            }
            return;
        }
        if (!self.singleMoved) {
            return;
        }
        id<RemoteViewDelegate> delegate = self.delegate;
        if (self.dragCandidate && !self.singleDownSent) {
            self.singleDownSent = YES;
            if ([delegate respondsToSelector:@selector(remoteView:didBeginDragAtX:y:)]) {
                [delegate remoteView:self didBeginDragAtX:self.cursorX y:self.cursorY];
            }
        }
        CGFloat sensitivity = 1.25;
        CGFloat width = CGRectIsEmpty(self.displayRect) ? self.bounds.size.width : self.displayRect.size.width;
        CGFloat height = CGRectIsEmpty(self.displayRect) ? self.bounds.size.height : self.displayRect.size.height;
        if (self.cursorRelative) {
            if ([delegate respondsToSelector:@selector(remoteView:didMoveRelativeX:y:)]) {
                [delegate remoteView:self didMoveRelativeX:dx * sensitivity y:dy * sensitivity];
            }
        }
        CGFloat nx = MAX(0.0, MIN(1.0, self.cursorX + dx * sensitivity / MAX(1.0, width)));
        CGFloat ny = MAX(0.0, MIN(1.0, self.cursorY + dy * sensitivity / MAX(1.0, height)));
        self.cursorX = nx;
        self.cursorY = ny;
        if (!self.cursorRelative && [delegate respondsToSelector:@selector(remoteView:didMoveDragToX:y:)]) {
            [delegate remoteView:self didMoveDragToX:nx y:ny];
        }
    }
}

- (void)touchesEnded:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    NSArray<UITouch *> *active = [self activeTouchesForEvent:event];
    if (!self.pointerMode) {
        if (active.count > 0) {
            return;
        }
        id<RemoteViewDelegate> delegate = self.delegate;
        if (self.absoluteTwoActive) {
            BOOL moved = self.absoluteTwoMoved;
            self.absoluteTwoActive = NO;
            self.absoluteTwoMoved = NO;
            if (!moved && self.controlEnabled) {
                if ([delegate respondsToSelector:@selector(remoteView:didRightClickAtX:y:)]) {
                    [delegate remoteView:self didRightClickAtX:self.cursorX y:self.cursorY];
                }
            }
            return;
        }
        if (self.absoluteActive) {
            BOOL moved = self.absoluteMoved;
            self.absoluteActive = NO;
            self.absoluteMoved = NO;
            if (!moved && self.controlEnabled) {
                if ([delegate respondsToSelector:@selector(remoteView:didTapAtX:y:)]) {
                    [delegate remoteView:self didTapAtX:self.cursorX y:self.cursorY];
                }
            }
            return;
        }
        return;
    }
    if (active.count > 0) {
        if (self.threeActive) {
            self.threeActive = NO;
            self.ignoreUntilUp = YES;
            return;
        }
        if (self.twoActive) {
            [self cancelLongPress];
            return;
        }
        return;
    }
    [self cancelLongPress];
    id<RemoteViewDelegate> delegate = self.delegate;
    if (self.threeActive) {
        self.threeActive = NO;
        self.ignoreUntilUp = NO;
        return;
    }
    if (self.twoActive) {
        if (self.twoDownSent) {
            self.twoDownSent = NO;
            if ([delegate respondsToSelector:@selector(remoteView:didRightMouseUpAtX:y:)]) {
                [delegate remoteView:self didRightMouseUpAtX:self.cursorX y:self.cursorY];
            }
        } else if (!self.twoMoved && !self.twoLongFired) {
            if (self.controlEnabled) {
                if ([delegate respondsToSelector:@selector(remoteView:didRightClickAtX:y:)]) {
                    [delegate remoteView:self didRightClickAtX:self.cursorX y:self.cursorY];
                }
            } else if ([delegate respondsToSelector:@selector(remoteViewDidAttemptBlockedAction:)]) {
                [delegate remoteViewDidAttemptBlockedAction:self];
            }
        }
        self.twoActive = NO;
        self.singleActive = NO;
        self.ignoreUntilUp = NO;
        return;
    }
    if (self.singleActive) {
        if (self.controlEnabled) {
            if (self.singleDownSent) {
                self.singleDownSent = NO;
                if ([delegate respondsToSelector:@selector(remoteView:didEndDragAtX:y:)]) {
                    [delegate remoteView:self didEndDragAtX:self.cursorX y:self.cursorY];
                }
            } else if (!self.singleMoved && !self.singleLongFired) {
                if ([delegate respondsToSelector:@selector(remoteView:didTapAtX:y:)]) {
                    [delegate remoteView:self didTapAtX:self.cursorX y:self.cursorY];
                }
                self.lastTapTime = CFAbsoluteTimeGetCurrent();
                self.lastTapPoint = self.singleStart;
            }
        } else if (!self.singleMoved) {
            if ([delegate respondsToSelector:@selector(remoteViewDidAttemptBlockedAction:)]) {
                [delegate remoteViewDidAttemptBlockedAction:self];
            }
        }
        self.singleActive = NO;
        self.ignoreUntilUp = NO;
    }
}

- (void)touchesCancelled:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    [self cancelLongPress];
    id<RemoteViewDelegate> delegate = self.delegate;
    if (self.singleDownSent && self.controlEnabled) {
        if ([delegate respondsToSelector:@selector(remoteView:didEndDragAtX:y:)]) {
            [delegate remoteView:self didEndDragAtX:self.cursorX y:self.cursorY];
        }
    }
    if (self.twoDownSent && self.controlEnabled) {
        if ([delegate respondsToSelector:@selector(remoteView:didRightMouseUpAtX:y:)]) {
            [delegate remoteView:self didRightMouseUpAtX:self.cursorX y:self.cursorY];
        }
    }
    [self resetGestureState];
}

@end
