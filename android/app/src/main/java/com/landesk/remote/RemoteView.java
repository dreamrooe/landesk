package com.landesk.remote;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Rect;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.AttributeSet;
import android.view.HapticFeedbackConstants;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;

/** Renders remote frames and translates pointer-style touch / D-pad gestures into remote mouse and keyboard events. */
public class RemoteView extends View {
    public interface Listener {
        void onOpenTools();

        void onModeBlocked();

        void onVideoRectChanged(Rect rect);
    }

    private static final int INVALID_POINTER = -1;
    private static final float MIN_ZOOM = 1f;
    private static final float MAX_ZOOM = 4f;
    private static final float ZOOM_STEP = 1.25f;
    private static final long DOUBLE_TAP_TIMEOUT = 320L;

    private Bitmap bitmap;
    private boolean videoActive = false;
    private int videoWidth = 0;
    private int videoHeight = 0;
    private boolean fullscreen = false;
    private final Paint bitmapPaint = new Paint(Paint.FILTER_BITMAP_FLAG | Paint.ANTI_ALIAS_FLAG);
    private final Paint textPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint cursorFillPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint cursorStrokePaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Rect baseRect = new Rect();
    private final Rect dstRect = new Rect();
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final int touchSlop;
    private final int longPressTimeout;

    private boolean controlMode = true;
    private float zoom = 1f;
    private float centerX = 0.5f;
    private float centerY = 0.5f;
    private float cursorX = 0.5f;
    private float cursorY = 0.5f;
    private boolean cursorVisible = true;
    private boolean cursorRelative = false;
    private boolean pointerMode = true;
    private Listener listener;

    private int activePointerId = INVALID_POINTER;
    private float downX;
    private float downY;
    private float lastX;
    private float lastY;
    private long downTime;
    private boolean movedEnough;
    private boolean longPressFired;
    private boolean longPressHeld;
    private boolean ignoreUntilUp;
    private boolean dragCandidate;
    private boolean dragging;
    private long lastTapTime;
    private float lastTapX;
    private float lastTapY;

    private boolean twoFinger;
    private long twoFingerDownTime;
    private boolean twoFingerMoved;
    private boolean twoLongPressHeld;
    private int twoMode;
    private float twoStartDist;
    private float twoStartMidX;
    private float twoStartMidY;
    private float twoLastMidX;
    private float twoLastMidY;
    private float pinchStartZoom;
    private float pinchAnchorX;
    private float pinchAnchorY;
    private float scrollAccum;
    private boolean threeFinger;
    private float threeStartY;
    private float threeLastY;
    private boolean threeMoved;

    private final Runnable longPressRunnable = new Runnable() {
        @Override
        public void run() {
            if (controlMode && !movedEnough && !twoFinger && !threeFinger && !longPressFired && !dragging) {
                longPressFired = true;
                longPressHeld = true;
                sendMouseButton("down", "left");
                performHapticFeedback(HapticFeedbackConstants.LONG_PRESS);
            }
        }
    };

    private final Runnable twoFingerLongPressRunnable = new Runnable() {
        @Override
        public void run() {
            if (controlMode && twoFinger && !twoFingerMoved && !threeFinger && !twoLongPressHeld) {
                twoLongPressHeld = true;
                sendMouseButton("down", "right");
                performHapticFeedback(HapticFeedbackConstants.LONG_PRESS);
            }
        }
    };

    public RemoteView(Context context) {
        this(context, null);
    }

    public RemoteView(Context context, AttributeSet attrs) {
        super(context, attrs);
        touchSlop = ViewConfiguration.get(context).getScaledTouchSlop();
        longPressTimeout = ViewConfiguration.getLongPressTimeout();
        bitmapPaint.setFilterBitmap(true);
        bitmapPaint.setAntiAlias(true);
        textPaint.setColor(0xFF8E8E93);
        textPaint.setTextSize(dp(16));
        textPaint.setTextAlign(Paint.Align.CENTER);
        cursorFillPaint.setColor(0xF2FFFFFF);
        cursorFillPaint.setStyle(Paint.Style.FILL);
        cursorStrokePaint.setColor(0xD90F172A);
        cursorStrokePaint.setStyle(Paint.Style.STROKE);
        cursorStrokePaint.setStrokeWidth(dp(1.5f));
        cursorStrokePaint.setStrokeJoin(Paint.Join.ROUND);
        setFocusable(true);
        setFocusableInTouchMode(true);
        setClickable(true);
    }

    public void setListener(Listener listener) {
        this.listener = listener;
    }

    public void setFrame(Bitmap newBitmap) {
        videoActive = false;
        if (bitmap != null && bitmap != newBitmap && !bitmap.isRecycled()) {
            bitmap.recycle();
        }
        bitmap = newBitmap;
        computeBaseRect();
        invalidate();
    }

    public void setVideoActive(int width, int height) {
        if (width <= 0 || height <= 0) {
            videoActive = false;
            videoWidth = 0;
            videoHeight = 0;
            computeBaseRect();
            invalidate();
            return;
        }
        videoActive = true;
        videoWidth = width;
        videoHeight = height;
        if (bitmap != null && !bitmap.isRecycled()) {
            bitmap.recycle();
        }
        bitmap = null;
        computeBaseRect();
        invalidate();
    }

    public void setFullscreen(boolean enabled) {
        if (fullscreen == enabled) {
            return;
        }
        fullscreen = enabled;
        computeBaseRect();
        ensureCursorVisible();
        invalidate();
    }

    public boolean isFullscreen() {
        return fullscreen;
    }

    public void release() {
        cancelPendingLongPress();
        releaseHeldButtons();
        if (bitmap != null && !bitmap.isRecycled()) {
            bitmap.recycle();
        }
        bitmap = null;
        videoActive = false;
        videoWidth = 0;
        videoHeight = 0;
        fullscreen = false;
        baseRect.setEmpty();
        dstRect.setEmpty();
    }

    private void releaseHeldButtons() {
        if (longPressHeld) {
            longPressHeld = false;
            sendMouseButton("up", "left");
        }
        if (twoLongPressHeld) {
            twoLongPressHeld = false;
            sendMouseButton("up", "right");
        }
        if (dragging) {
            dragging = false;
            sendMouseButton("up", "left");
        }
    }

    public void setControlMode(boolean enabled) {
        controlMode = enabled;
        if (!enabled) {
            cancelPendingLongPress();
            releaseHeldButtons();
            twoFinger = false;
            threeFinger = false;
            twoMode = 0;
            ignoreUntilUp = true;
        }
    }

    public boolean isControlMode() {
        return controlMode;
    }

    public void setCursor(float nx, float ny) {
        cursorX = clamp01(nx);
        cursorY = clamp01(ny);
        ensureCursorVisible();
        invalidate();
    }

    public float getCursorX() {
        return cursorX;
    }

    public float getCursorY() {
        return cursorY;
    }

    public void setPointerMode(boolean enabled) {
        pointerMode = enabled;
        invalidate();
    }

    public boolean isPointerMode() {
        return pointerMode;
    }

    private void updateCursorFromTouch(float x, float y) {
        float left = dstRect.isEmpty() ? 0f : dstRect.left;
        float top = dstRect.isEmpty() ? 0f : dstRect.top;
        float width = dstRect.isEmpty() ? Math.max(1f, getWidth()) : Math.max(1f, dstRect.width());
        float height = dstRect.isEmpty() ? Math.max(1f, getHeight()) : Math.max(1f, dstRect.height());
        cursorX = clamp01((x - left) / width);
        cursorY = clamp01((y - top) / height);
    }

    public void setCursorState(boolean visible, boolean relative) {
        cursorVisible = visible;
        cursorRelative = relative;
        invalidate();
    }

    public boolean isCursorRelative() {
        return cursorRelative;
    }

    private void sendMouseButton(String action, String button) {
        if (cursorRelative) {
            RemoteSession.getInstance().sendMouseButtonRelative(action, button);
        } else {
            RemoteSession.getInstance().sendMouseButton(action, button, cursorX, cursorY);
        }
    }

    public float getZoom() {
        return zoom;
    }

    public void zoomIn() {
        setZoom(zoom * ZOOM_STEP);
    }

    public void zoomOut() {
        setZoom(zoom / ZOOM_STEP);
    }

    public void resetZoom() {
        setZoom(1f);
    }

    public void setZoom(float value) {
        float next = clamp(value, MIN_ZOOM, MAX_ZOOM);
        if (next <= 1.001f) {
            zoom = 1f;
            centerX = 0.5f;
            centerY = 0.5f;
        } else {
            zoom = next;
            clampCenter();
        }
        updateDisplayRect();
        ensureCursorVisible();
        invalidate();
    }

    private float dp(float value) {
        return value * getResources().getDisplayMetrics().density;
    }

    private static float clamp01(float value) {
        if (Float.isNaN(value)) {
            return 0.5f;
        }
        return Math.max(0f, Math.min(1f, value));
    }

    private static float clamp(float value, float min, float max) {
        if (Float.isNaN(value)) {
            return min;
        }
        return Math.max(min, Math.min(max, value));
    }

    private void cancelPendingLongPress() {
        handler.removeCallbacks(longPressRunnable);
        handler.removeCallbacks(twoFingerLongPressRunnable);
    }

    private void notifyBlocked() {
        if (listener != null) {
            listener.onModeBlocked();
        }
    }

    @Override
    protected void onSizeChanged(int w, int h, int oldw, int oldh) {
        super.onSizeChanged(w, h, oldw, oldh);
        computeBaseRect();
    }

    private void computeBaseRect() {
        int sourceWidth;
        int sourceHeight;
        if (videoActive && videoWidth > 0 && videoHeight > 0) {
            sourceWidth = videoWidth;
            sourceHeight = videoHeight;
        } else if (bitmap != null && !bitmap.isRecycled()) {
            sourceWidth = bitmap.getWidth();
            sourceHeight = bitmap.getHeight();
        } else {
            baseRect.setEmpty();
            dstRect.setEmpty();
            return;
        }
        int w = getWidth();
        int h = getHeight();
        if (w <= 0 || h <= 0) {
            baseRect.setEmpty();
            dstRect.setEmpty();
            return;
        }
        float scaleX = w / (float) sourceWidth;
        float scaleY = h / (float) sourceHeight;
        float scale = fullscreen ? Math.max(scaleX, scaleY) : Math.min(scaleX, scaleY);
        int bw = Math.max(1, Math.round(sourceWidth * scale));
        int bh = Math.max(1, Math.round(sourceHeight * scale));
        int left = (w - bw) / 2;
        int top = (h - bh) / 2;
        baseRect.set(left, top, left + bw, top + bh);
        updateDisplayRect();
    }

    private void clampCenter() {
        if (baseRect.isEmpty() || getWidth() <= 0 || getHeight() <= 0) {
            return;
        }
        float visibleW = getWidth() / (baseRect.width() * zoom);
        float visibleH = getHeight() / (baseRect.height() * zoom);
        float halfW = Math.min(0.5f, visibleW / 2f);
        float halfH = Math.min(0.5f, visibleH / 2f);
        centerX = clamp(centerX, halfW, 1f - halfW);
        centerY = clamp(centerY, halfH, 1f - halfH);
    }

    private void updateDisplayRect() {
        if (baseRect.isEmpty()) {
            dstRect.setEmpty();
            notifyVideoRect();
            return;
        }
        float w = baseRect.width() * zoom;
        float h = baseRect.height() * zoom;
        float left = getWidth() / 2f - centerX * w;
        float top = getHeight() / 2f - centerY * h;
        dstRect.set(Math.round(left), Math.round(top), Math.round(left + w), Math.round(top + h));
        notifyVideoRect();
    }

    private void notifyVideoRect() {
        if (listener == null) {
            return;
        }
        if (videoActive && !dstRect.isEmpty()) {
            listener.onVideoRectChanged(new Rect(dstRect));
        } else {
            listener.onVideoRectChanged(new Rect(0, 0, getWidth(), getHeight()));
        }
    }

    private void ensureCursorVisible() {
        if ((!fullscreen && zoom <= 1.001f) || baseRect.isEmpty() || dstRect.isEmpty() || getWidth() <= 0 || getHeight() <= 0) {
            return;
        }
        float margin = Math.max(dp(24), Math.min(getWidth(), getHeight()) * 0.08f);
        float sx = dstRect.left + cursorX * dstRect.width();
        float sy = dstRect.top + cursorY * dstRect.height();
        float width = baseRect.width() * zoom;
        float height = baseRect.height() * zoom;
        boolean changed = false;
        if (sx < margin) {
            centerX -= (margin - sx) / width;
            changed = true;
        } else if (sx > getWidth() - margin) {
            centerX += (sx - (getWidth() - margin)) / width;
            changed = true;
        }
        if (sy < margin) {
            centerY -= (margin - sy) / height;
            changed = true;
        } else if (sy > getHeight() - margin) {
            centerY += (sy - (getHeight() - margin)) / height;
            changed = true;
        }
        if (changed) {
            clampCenter();
            updateDisplayRect();
            invalidate();
        }
    }

    @Override
    protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        if (videoActive) {
            if (baseRect.isEmpty()) {
                computeBaseRect();
            }
            if (pointerMode) {
                drawCursor(canvas);
            }
            return;
        }
        canvas.drawColor(Color.BLACK);
        if (bitmap != null && !bitmap.isRecycled()) {
            if (baseRect.isEmpty()) {
                computeBaseRect();
            }
            if (!dstRect.isEmpty()) {
                canvas.drawBitmap(bitmap, null, dstRect, bitmapPaint);
            }
        } else {
            canvas.drawText("正在等待电脑画面…", getWidth() / 2f, getHeight() / 2f, textPaint);
        }
        if (pointerMode) {
            drawCursor(canvas);
        }
    }

    private void drawCursor(Canvas canvas) {
        if (dstRect.isEmpty()) {
            return;
        }
        float px = dstRect.left + cursorX * dstRect.width();
        float py = dstRect.top + cursorY * dstRect.height();
        float margin = dp(14);
        if (px < -margin || px > getWidth() + margin || py < -margin || py > getHeight() + margin) {
            return;
        }
        float s = dp(1.0f);
        Path arrow = new Path();
        arrow.moveTo(px, py);
        arrow.lineTo(px, py + 17f * s);
        arrow.lineTo(px + 4.5f * s, py + 13f * s);
        arrow.lineTo(px + 7.5f * s, py + 20f * s);
        arrow.lineTo(px + 10.2f * s, py + 19f * s);
        arrow.lineTo(px + 7.2f * s, py + 12f * s);
        arrow.lineTo(px + 13f * s, py + 12f * s);
        arrow.close();
        canvas.drawPath(arrow, cursorFillPaint);
        canvas.drawPath(arrow, cursorStrokePaint);
    }

    private float averageX(MotionEvent event) {
        int count = Math.min(2, event.getPointerCount());
        float sum = 0f;
        for (int i = 0; i < count; i++) {
            sum += event.getX(i);
        }
        return count > 0 ? sum / count : 0f;
    }

    private float averageY(MotionEvent event) {
        int count = Math.min(2, event.getPointerCount());
        float sum = 0f;
        for (int i = 0; i < count; i++) {
            sum += event.getY(i);
        }
        return count > 0 ? sum / count : 0f;
    }

    private float pointerDistance(MotionEvent event) {
        if (event.getPointerCount() < 2) {
            return 1f;
        }
        float dx = event.getX(0) - event.getX(1);
        float dy = event.getY(0) - event.getY(1);
        return Math.max(1f, (float) Math.hypot(dx, dy));
    }

    private void beginTwoFinger(MotionEvent event) {
        cancelPendingLongPress();
        releaseHeldButtons();
        twoFinger = true;
        twoFingerDownTime = SystemClock.uptimeMillis();
        twoFingerMoved = false;
        twoLongPressHeld = false;
        twoMode = 0;
        scrollAccum = 0f;
        twoStartMidX = twoLastMidX = averageX(event);
        twoStartMidY = twoLastMidY = averageY(event);
        twoStartDist = pointerDistance(event);
        pinchStartZoom = zoom;
        if (!baseRect.isEmpty()) {
            pinchAnchorX = clamp01(centerX + (twoStartMidX - getWidth() / 2f) / (baseRect.width() * zoom));
            pinchAnchorY = clamp01(centerY + (twoStartMidY - getHeight() / 2f) / (baseRect.height() * zoom));
        } else {
            pinchAnchorX = centerX;
            pinchAnchorY = centerY;
        }
        ignoreUntilUp = false;
        if (controlMode) {
            handler.postDelayed(twoFingerLongPressRunnable, longPressTimeout);
        }
    }

    private void finishTwoFinger(long eventTime) {
        if (!twoFinger) {
            return;
        }
        cancelPendingLongPress();
        boolean tap = !twoFingerMoved && (eventTime - twoFingerDownTime) < 350;
        boolean wasLong = twoLongPressHeld;
        twoLongPressHeld = false;
        twoFinger = false;
        ignoreUntilUp = true;
        scrollAccum = 0f;
        twoMode = 0;
        if (wasLong) {
            if (controlMode) {
                sendMouseButton("up", "right");
            }
        } else if (tap) {
            if (controlMode) {
                sendMouseButton("click", "right");
            } else {
                notifyBlocked();
            }
        }
    }

    private void handleTwoFingerMove(MotionEvent event) {
        if (event.getPointerCount() < 2 || twoLongPressHeld) {
            return;
        }
        float midX = averageX(event);
        float midY = averageY(event);
        float dist = pointerDistance(event);
        float dx = midX - twoLastMidX;
        float dy = midY - twoLastMidY;
        if (twoMode == 0) {
            float distDelta = Math.abs(dist - twoStartDist);
            float midMove = (float) Math.hypot(midX - twoStartMidX, midY - twoStartMidY);
            float ratio = dist / twoStartDist;
            if (distDelta > dp(12) && (ratio > 1.08f || ratio < 0.92f)) {
                twoMode = 2;
            } else if ((zoom > 1.01f || fullscreen) && midMove > touchSlop) {
                twoMode = 3;
            } else if (midMove > touchSlop) {
                twoMode = 4;
            }
            if (twoMode != 0) {
                cancelPendingLongPress();
            }
        }
        if (twoMode == 2) {
            if (!baseRect.isEmpty()) {
                zoom = clamp(pinchStartZoom * (dist / twoStartDist), MIN_ZOOM, MAX_ZOOM);
                centerX = pinchAnchorX - (midX - getWidth() / 2f) / (baseRect.width() * zoom);
                centerY = pinchAnchorY - (midY - getHeight() / 2f) / (baseRect.height() * zoom);
                clampCenter();
                updateDisplayRect();
                invalidate();
            }
            twoFingerMoved = true;
        } else if (twoMode == 3) {
            if (!baseRect.isEmpty()) {
                centerX -= dx / (baseRect.width() * zoom);
                centerY -= dy / (baseRect.height() * zoom);
                clampCenter();
                updateDisplayRect();
                invalidate();
            }
            twoFingerMoved = true;
        } else if (twoMode == 4) {
            twoFingerMoved = true;
        }
        twoLastMidX = midX;
        twoLastMidY = midY;
    }

    private float averageY3(MotionEvent event) {
        int count = Math.min(3, event.getPointerCount());
        float sum = 0f;
        for (int i = 0; i < count; i++) {
            sum += event.getY(i);
        }
        return count > 0 ? sum / count : 0f;
    }

    private void beginThreeFinger(MotionEvent event) {
        cancelPendingLongPress();
        releaseHeldButtons();
        twoFinger = false;
        twoMode = 0;
        twoFingerMoved = false;
        twoLongPressHeld = false;
        scrollAccum = 0f;
        threeFinger = true;
        threeMoved = false;
        threeStartY = threeLastY = averageY3(event);
        ignoreUntilUp = false;
    }

    private void handleThreeFingerMove(MotionEvent event) {
        if (event.getPointerCount() < 3) {
            return;
        }
        float y = averageY3(event);
        float dy = y - threeLastY;
        threeLastY = y;
        if (Math.abs(y - threeStartY) > touchSlop) {
            threeMoved = true;
        }
        if (controlMode) {
            scrollAccum += dy;
            float threshold = dp(34);
            while (scrollAccum > threshold) {
                RemoteSession.getInstance().sendWheel(120);
                scrollAccum -= threshold;
            }
            while (scrollAccum < -threshold) {
                RemoteSession.getInstance().sendWheel(-120);
                scrollAccum += threshold;
            }
        }
    }

    private void finishThreeFinger() {
        if (!threeFinger) {
            return;
        }
        threeFinger = false;
        ignoreUntilUp = true;
        scrollAccum = 0f;
        threeMoved = false;
    }

    @Override
    public boolean onTouchEvent(MotionEvent event) {
        int action = event.getActionMasked();
        switch (action) {
            case MotionEvent.ACTION_DOWN:
                activePointerId = event.getPointerId(0);
                downX = lastX = event.getX(0);
                downY = lastY = event.getY(0);
                downTime = SystemClock.uptimeMillis();
                movedEnough = false;
                longPressFired = false;
                longPressHeld = false;
                twoLongPressHeld = false;
                ignoreUntilUp = false;
                dragging = false;
                twoFinger = false;
                threeFinger = false;
                twoMode = 0;
                scrollAccum = 0f;
                dragCandidate = controlMode
                        && (downTime - lastTapTime < DOUBLE_TAP_TIMEOUT)
                        && Math.hypot(downX - lastTapX, downY - lastTapY) < touchSlop * 2f;
                cancelPendingLongPress();
                if (controlMode) {
                    if (!pointerMode) {
                        updateCursorFromTouch(downX, downY);
                        RemoteSession.getInstance().sendMouseMove(cursorX, cursorY);
                        invalidate();
                    }
                    handler.postDelayed(longPressRunnable, longPressTimeout);
                }
                return true;

            case MotionEvent.ACTION_POINTER_DOWN:
                if (event.getPointerCount() >= 3 && !threeFinger) {
                    beginThreeFinger(event);
                } else if (event.getPointerCount() >= 2 && !twoFinger && !threeFinger) {
                    beginTwoFinger(event);
                }
                return true;

            case MotionEvent.ACTION_MOVE:
                if (threeFinger) {
                    handleThreeFingerMove(event);
                    return true;
                }
                if (twoFinger) {
                    handleTwoFingerMove(event);
                    return true;
                }
                if (ignoreUntilUp) {
                    return true;
                }
                int index = event.findPointerIndex(activePointerId);
                if (index < 0) {
                    return true;
                }
                float x = event.getX(index);
                float y = event.getY(index);
                float dx = x - lastX;
                float dy = y - lastY;
                if (!movedEnough && Math.hypot(x - downX, y - downY) > touchSlop) {
                    movedEnough = true;
                    cancelPendingLongPress();
                }
                if (!controlMode) {
                    if (movedEnough && (zoom > 1.01f || fullscreen) && !baseRect.isEmpty()) {
                        centerX -= dx / (baseRect.width() * zoom);
                        centerY -= dy / (baseRect.height() * zoom);
                        clampCenter();
                        updateDisplayRect();
                        invalidate();
                    }
                } else if (movedEnough) {
                    if (dragCandidate && !dragging && !longPressHeld) {
                        dragging = true;
                        sendMouseButton("down", "left");
                    }
                    if (!pointerMode) {
                        updateCursorFromTouch(x, y);
                        RemoteSession.getInstance().sendMouseMove(cursorX, cursorY);
                        invalidate();
                    } else {
                        float sensitivity = 1.25f;
                        float width = dstRect.isEmpty() ? getWidth() : dstRect.width();
                        float height = dstRect.isEmpty() ? getHeight() : dstRect.height();
                        if (cursorRelative) {
                            RemoteSession.getInstance().sendMouseMoveRelative(dx * sensitivity, dy * sensitivity);
                        }
                        cursorX = clamp01(cursorX + dx * sensitivity / Math.max(1f, width));
                        cursorY = clamp01(cursorY + dy * sensitivity / Math.max(1f, height));
                        if (!cursorRelative) {
                            RemoteSession.getInstance().sendMouseMove(cursorX, cursorY);
                        }
                        ensureCursorVisible();
                        invalidate();
                    }
                }
                lastX = x;
                lastY = y;
                return true;

            case MotionEvent.ACTION_POINTER_UP:
                if (threeFinger) {
                    finishThreeFinger();
                } else if (twoFinger) {
                    finishTwoFinger(event.getEventTime());
                }
                return true;

            case MotionEvent.ACTION_UP:
                cancelPendingLongPress();
                if (threeFinger) {
                    finishThreeFinger();
                    return true;
                }
                if (twoFinger) {
                    finishTwoFinger(event.getEventTime());
                    return true;
                }
                if (ignoreUntilUp) {
                    ignoreUntilUp = false;
                    activePointerId = INVALID_POINTER;
                    return true;
                }
                if (controlMode) {
                    if (longPressHeld) {
                        longPressHeld = false;
                        sendMouseButton("up", "left");
                    } else if (dragging) {
                        dragging = false;
                        sendMouseButton("up", "left");
                    } else if (!movedEnough && !longPressFired) {
                        sendMouseButton("click", "left");
                        lastTapTime = SystemClock.uptimeMillis();
                        lastTapX = downX;
                        lastTapY = downY;
                    }
                } else if (!movedEnough) {
                    notifyBlocked();
                }
                activePointerId = INVALID_POINTER;
                return true;

            case MotionEvent.ACTION_CANCEL:
                cancelPendingLongPress();
                releaseHeldButtons();
                twoFinger = false;
                threeFinger = false;
                ignoreUntilUp = false;
                twoMode = 0;
                activePointerId = INVALID_POINTER;
                return true;

            default:
                return super.onTouchEvent(event);
        }
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        switch (keyCode) {
            case KeyEvent.KEYCODE_DPAD_LEFT:
            case KeyEvent.KEYCODE_DPAD_RIGHT:
            case KeyEvent.KEYCODE_DPAD_UP:
            case KeyEvent.KEYCODE_DPAD_DOWN: {
                if (!controlMode) {
                    notifyBlocked();
                    return true;
                }
                float step = 0.012f * (1f + Math.min(event.getRepeatCount(), 8) * 0.35f);
                if (cursorRelative) {
                    float pixels = 14f * (1f + Math.min(event.getRepeatCount(), 8) * 0.35f);
                    float rdx = keyCode == KeyEvent.KEYCODE_DPAD_LEFT ? -pixels : keyCode == KeyEvent.KEYCODE_DPAD_RIGHT ? pixels : 0f;
                    float rdy = keyCode == KeyEvent.KEYCODE_DPAD_UP ? -pixels : keyCode == KeyEvent.KEYCODE_DPAD_DOWN ? pixels : 0f;
                    RemoteSession.getInstance().sendMouseMoveRelative(rdx, rdy);
                } else {
                    if (keyCode == KeyEvent.KEYCODE_DPAD_LEFT) {
                        cursorX = clamp01(cursorX - step);
                    } else if (keyCode == KeyEvent.KEYCODE_DPAD_RIGHT) {
                        cursorX = clamp01(cursorX + step);
                    } else if (keyCode == KeyEvent.KEYCODE_DPAD_UP) {
                        cursorY = clamp01(cursorY - step);
                    } else {
                        cursorY = clamp01(cursorY + step);
                    }
                    RemoteSession.getInstance().sendMouseMove(cursorX, cursorY);
                    ensureCursorVisible();
                    invalidate();
                }
                return true;
            }
            case KeyEvent.KEYCODE_DPAD_CENTER:
            case KeyEvent.KEYCODE_ENTER:
            case KeyEvent.KEYCODE_NUMPAD_ENTER:
            case KeyEvent.KEYCODE_BUTTON_A:
                if (!controlMode) {
                    notifyBlocked();
                    return true;
                }
                sendMouseButton("click", "left");
                return true;
            case KeyEvent.KEYCODE_MENU:
                if (listener != null) {
                    listener.onOpenTools();
                }
                return true;
            case KeyEvent.KEYCODE_DEL:
                if (!controlMode) {
                    notifyBlocked();
                    return true;
                }
                RemoteSession.getInstance().sendKeyTap("backspace");
                return true;
            case KeyEvent.KEYCODE_FORWARD_DEL:
                if (!controlMode) {
                    notifyBlocked();
                    return true;
                }
                RemoteSession.getInstance().sendKeyTap("delete");
                return true;
            case KeyEvent.KEYCODE_ESCAPE:
                if (!controlMode) {
                    notifyBlocked();
                    return true;
                }
                RemoteSession.getInstance().sendKeyTap("esc");
                return true;
            case KeyEvent.KEYCODE_TAB:
                if (!controlMode) {
                    notifyBlocked();
                    return true;
                }
                RemoteSession.getInstance().sendKeyTap("tab");
                return true;
            default:
                return super.onKeyDown(keyCode, event);
        }
    }

    @Override
    public boolean onKeyUp(int keyCode, KeyEvent event) {
        switch (keyCode) {
            case KeyEvent.KEYCODE_DPAD_LEFT:
            case KeyEvent.KEYCODE_DPAD_RIGHT:
            case KeyEvent.KEYCODE_DPAD_UP:
            case KeyEvent.KEYCODE_DPAD_DOWN:
            case KeyEvent.KEYCODE_DPAD_CENTER:
            case KeyEvent.KEYCODE_ENTER:
            case KeyEvent.KEYCODE_NUMPAD_ENTER:
            case KeyEvent.KEYCODE_BUTTON_A:
            case KeyEvent.KEYCODE_MENU:
            case KeyEvent.KEYCODE_DEL:
            case KeyEvent.KEYCODE_FORWARD_DEL:
            case KeyEvent.KEYCODE_ESCAPE:
            case KeyEvent.KEYCODE_TAB:
                return true;
            default:
                return super.onKeyUp(keyCode, event);
        }
    }

    @Override
    public boolean performClick() {
        return super.performClick();
    }

    @Override
    protected void onDetachedFromWindow() {
        cancelPendingLongPress();
        releaseHeldButtons();
        super.onDetachedFromWindow();
    }
}
