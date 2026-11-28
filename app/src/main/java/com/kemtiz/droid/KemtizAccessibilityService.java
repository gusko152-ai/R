package com.kemtiz.droid;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Path;
import android.hardware.HardwareBuffer;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;

import com.google.mlkit.vision.common.InputImage;
import com.google.mlkit.vision.text.Text;
import com.google.mlkit.vision.text.TextRecognition;
import com.google.mlkit.vision.text.latin.TextRecognizerOptions;

import java.util.concurrent.Executor;

public class KemtizAccessibilityService extends AccessibilityService {
    public interface OcrCallback { void onResult(String text); void onError(String error); }
    public static volatile KemtizAccessibilityService instance;
    private final Handler main = new Handler(Looper.getMainLooper());

    @Override public void onServiceConnected() { super.onServiceConnected(); instance = this; }
    @Override public void onAccessibilityEvent(AccessibilityEvent event) {}
    @Override public void onInterrupt() { }
    @Override public void onDestroy() { if (instance == this) instance = null; super.onDestroy(); }

    public void tap(float x, float y, Runnable done) {
        Path p = new Path(); p.moveTo(x, y);
        GestureDescription g = new GestureDescription.Builder()
                .addStroke(new GestureDescription.StrokeDescription(p, 0, 70)).build();
        dispatchGesture(g, new GestureResultCallback() {
            @Override public void onCompleted(GestureDescription gestureDescription) { if(done!=null) done.run(); }
        }, main);
    }

    public void pasteText(String value) {
        ClipboardManager cm = (ClipboardManager)getSystemService(Context.CLIPBOARD_SERVICE);
        cm.setPrimaryClip(ClipData.newPlainText("KEMTIZ price", value));
        main.postDelayed(() -> {
            AccessibilityNodeInfo root = getRootInActiveWindow();
            if (root == null) return;
            AccessibilityNodeInfo focus = root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
            if (focus == null) focus = root;
            if (Build.VERSION.SDK_INT >= 21) {
                BundleCompat.performSetText(focus, value);
            }
            focus.performAction(AccessibilityNodeInfo.ACTION_PASTE);
            root.recycle();
        }, 250);
    }

    public void captureText(OcrCallback callback) {
        if (Build.VERSION.SDK_INT < 30) { callback.onError("Снимок экрана через Accessibility требует Android 11+"); return; }
        takeScreenshot(android.view.Display.DEFAULT_DISPLAY, getMainExecutor(), new TakeScreenshotCallback() {
            @Override public void onSuccess(ScreenshotResult result) {
                HardwareBuffer buffer = result.getHardwareBuffer();
                Bitmap bitmap = Bitmap.wrapHardwareBuffer(buffer, result.getColorSpace());
                if (bitmap == null) { buffer.close(); callback.onError("Не удалось получить Bitmap"); return; }
                Bitmap copy = bitmap.copy(Bitmap.Config.ARGB_8888, false);
                bitmap.recycle(); buffer.close();
                InputImage image = InputImage.fromBitmap(copy, 0);
                TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS).process(image)
                    .addOnSuccessListener(text -> { callback.onResult(text.getText()); copy.recycle(); })
                    .addOnFailureListener(e -> { callback.onError(e.getMessage()); copy.recycle(); });
            }
            @Override public void onFailure(int errorCode) { callback.onError("Ошибка снимка экрана: " + errorCode); }
        });
    }
}
