package dev.selteck.client;

import java.util.ArrayList;
import java.util.List;

public final class SelteckSettings {
    private SelteckSettings() {}
    public static String itemName = "";
    public static String maxPrice = "500000";
    public static String minCount = "0";
    public static String purchaseLimit = "1";
    public static String enchantments = "";
    public static String durability = "";
    public static int purchaseDelayMs = 100;
    public static int refreshIntervalMs = 1000;
    public static boolean enchantedMode = false;
    public static boolean running = false;
    public static int successfulPurchases = 0;
    public static final List<String> history = new ArrayList<>();
    public static String status = "Ожидание";
}
