package com.kemtiz.droid;

import android.os.Build;
import android.os.Bundle;
import android.view.accessibility.AccessibilityNodeInfo;

final class BundleCompat {
    private BundleCompat() {}
    static void performSetText(AccessibilityNodeInfo node, String value) {
        if (Build.VERSION.SDK_INT < 21) return;
        Bundle args = new Bundle();
        args.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, value);
        node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args);
    }
}
