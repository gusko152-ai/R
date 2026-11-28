package com.kemtiz.droid;

import android.app.Service;
import android.content.Intent;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.util.Log;

import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public class AutomationService extends Service {
    private static final String TAG = "KEMTIZ";
    private final Handler handler = new Handler(Looper.getMainLooper());
    private boolean running = false;
    private long lastCapture = 0;
    private double previousRequest = 0, minimumPrice = 0, balance = 0;
    private boolean busy = false;

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        String action = intent == null ? "start" : intent.getAction();
        if ("stop".equals(action)) { running = false; stopSelf(); return START_NOT_STICKY; }
        running = true; tick(); return START_STICKY;
    }
    @Override public IBinder onBind(Intent intent) { return null; }
    @Override public void onDestroy() { running=false; handler.removeCallbacksAndMessages(null); super.onDestroy(); }

    private int d(String key, int fallback) { return getSharedPreferences("kemtiz",0).getInt(key,fallback); }
    private double s(String key,double fallback) { return Double.longBitsToDouble(getSharedPreferences("kemtiz",0).getLong(key,Double.doubleToLongBits(fallback))); }
    private void log(String text) { Log.i(TAG,text); MainActivity.logLine(text); }
    private double number(String text) {
        Matcher m=Pattern.compile("(?<!\\d)(\\d{1,6}(?:[.,]\\d{1,2})?)(?!\\d)").matcher(text.replace(" ",""));
        double best=0; while(m.find()) try { best=Double.parseDouble(m.group(1).replace(',','.')); } catch(Exception ignored) {}
        return best;
    }
    private String regionText(String all, String key) {
        // OCR result includes recognized text; exact region filtering is refined after testing on the emulator.
        return all;
    }
    private void tick() {
        if(!running || busy) return;
        KemtizAccessibilityService a=KemtizAccessibilityService.instance;
        if(a==null) { log("ОШИБКА: включи службу KEMTIZ Droid в специальных возможностях."); handler.postDelayed(this::tick,1500); return; }
        busy=true;
        a.captureText(new KemtizAccessibilityService.OcrCallback() {
            @Override public void onResult(String text) {
                busy=false;
                log("OCR: "+text.replace("\n"," | "));
                // Safe initial mode: screenshot/OCR monitoring only. Trading actions are enabled only after
                // per-region OCR and cancel-marker calibration is verified for this BlueStacks build.
                handler.postDelayed(AutomationService.this::tick, Math.max(250,d("loop_delay_ms",350)));
            }
            @Override public void onError(String error) { busy=false; log(error); handler.postDelayed(AutomationService.this::tick,1200); }
        });
    }
}
