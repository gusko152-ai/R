package com.kemtiz.droid;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.view.accessibility.AccessibilityManager;
import android.content.Context;
import android.widget.*;
import android.text.InputType;

import java.util.LinkedHashMap;
import java.util.Map;

public class MainActivity extends Activity {
    private static TextView logView;
    private final Map<String,EditText> fields = new LinkedHashMap<>();
    private final Map<String,String> labels = new LinkedHashMap<>();

    @Override public void onCreate(Bundle b) {
        super.onCreate(b);
        getWindow().setStatusBarColor(0xff111827);
        LinearLayout root=new LinearLayout(this); root.setOrientation(1); root.setPadding(18,18,18,18); root.setBackgroundColor(0xfff4f6fa);
        TextView title=new TextView(this); title.setText("KEMTIZ DROID"); title.setTextSize(25); title.setTextColor(0xff111827); title.setGravity(Gravity.CENTER_VERTICAL); title.setPadding(0,0,0,12); root.addView(title);
        TextView subtitle=new TextView(this); subtitle.setText("Android / BlueStacks • координаты • задержки • OCR • вставка без AutoHotkey"); subtitle.setTextSize(13); root.addView(subtitle);
        Button accessibility=button("1. Включить службу доступности"); accessibility.setOnClickListener(v->startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))); root.addView(accessibility);
        Button overlay=button("2. Разрешение поверх окон"); overlay.setOnClickListener(v->{ if(Build.VERSION.SDK_INT>=23) { Intent i=new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:"+getPackageName())); startActivity(i); }}); root.addView(overlay);
        Button save=button("СОХРАНИТЬ НАСТРОЙКИ"); save.setOnClickListener(v->saveFields()); root.addView(save);
        Button test=button("ТЕСТ СНИМКА + OCR"); test.setOnClickListener(v->{ KemtizAccessibilityService a=KemtizAccessibilityService.instance; if(a==null){logLine("Служба доступности не включена");return;} a.captureText(new KemtizAccessibilityService.OcrCallback(){public void onResult(String t){logLine("OCR TEST: "+t);} public void onError(String e){logLine(e);}}); }); root.addView(test);
        Button start=button("▶ ЗАПУСТИТЬ МОНИТОРИНГ"); start.setOnClickListener(v->{saveFields(); startService(new Intent(this,AutomationService.class));logLine("Мониторинг запущен");}); root.addView(start);
        Button stop=button("■ ОСТАНОВИТЬ"); stop.setOnClickListener(v->{Intent i=new Intent(this,AutomationService.class);i.setAction("stop");startService(i);logLine("Остановка запрошена");}); root.addView(stop);

        ScrollView scroll=new ScrollView(this); LinearLayout content=new LinearLayout(this); content.setOrientation(1);
        section(content,"КООРДИНАТЫ (X1,Y1,X2,Y2 для областей; X,Y для точек)");
        addField(content,"request","S1–S2: область цены заявки","1279,113,1366,143");
        addField(content,"minimum","S3–S4: область минимальной цены","738,279,837,309");
        addField(content,"balance","S5–S6: область баланса","1457,25,1556,57");
        addField(content,"open_order","S7: открыть окно заявки","1493,129");
        addField(content,"confirm","S9: подтвердить","826,494");
        addField(content,"cancel","S10: отменить","1509,198");
        addField(content,"price_input","S12: поле цены","786,300");
        addField(content,"close","CLOSE: закрыть окно","1232,185");
        addField(content,"cancel_check","CANCEL_CHECK: маркер отмены","1509,198");
        section(content,"ЗАДЕРЖКИ (мс)");
        addField(content,"order_cancel_wait_ms","Ожидание до отмены заявки","1500");
        addField(content,"max_repeat_orders","Число попыток","2");
        addField(content,"keyboard_delay_ms","Ожидание после фокуса поля","1000");
        addField(content,"before_paste_delay_ms","Пауза перед вставкой","300");
        addField(content,"after_paste_delay_ms","Пауза после вставки","300");
        addField(content,"after_confirm_delay_ms","Пауза после подтверждения","300");
        addField(content,"refresh_interval_ms","Интервал обновления","10000");
        addField(content,"loop_delay_ms","Интервал мониторинга","350");
        section(content,"ТОРГОВЫЕ ПАРАМЕТРЫ");
        addField(content,"increment_gold","Шаг цены (G)","0.02");
        addField(content,"safe_zone_gold","Безопасный запас (G)","0.10");
        addField(content,"commission_rate","Комиссия (0.20 = 20%)","0.20");
        scroll.addView(content); root.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));
        section(root,"ЖУРНАЛ");
        logView=new TextView(this); logView.setTextSize(11); logView.setTextColor(0xffd1fae5); logView.setBackgroundColor(0xff111827); logView.setPadding(10,10,10,10);
        ScrollView logs=new ScrollView(this); logs.addView(logView); root.addView(logs,new LinearLayout.LayoutParams(-1,130));
        setContentView(root); loadFields();
    }

    private Button button(String t){Button b=new Button(this);b.setText(t);return b;}
    private void section(LinearLayout p,String t){TextView v=new TextView(this);v.setText(t);v.setTextColor(0xff1d4ed8);v.setTextSize(14);v.setPadding(0,16,0,6);p.addView(v);}
    private void addField(LinearLayout p,String key,String label,String value){
        TextView l=new TextView(this);l.setText(label);l.setTextColor(0xff374151);p.addView(l);
        EditText e=new EditText(this);e.setSingleLine(true);e.setTextSize(14);e.setInputType(InputType.TYPE_CLASS_TEXT);e.setText(value);p.addView(e);fields.put(key,e);
    }
    private void loadFields(){
        android.content.SharedPreferences p=getSharedPreferences("kemtiz",0);
        for(Map.Entry<String,EditText> e:fields.entrySet()) e.getValue().setText(p.getString(e.getKey(),e.getValue().getText().toString()));
    }
    private void saveFields(){
        android.content.SharedPreferences.Editor p=getSharedPreferences("kemtiz",0).edit();
        for(Map.Entry<String,EditText> e:fields.entrySet()) p.putString(e.getKey(),e.getValue().getText().toString());
        p.apply(); logLine("Настройки сохранены");
    }
    public static void logLine(String s){ if(logView!=null) logView.post(()->logView.append("• "+s+"\n")); }
}
