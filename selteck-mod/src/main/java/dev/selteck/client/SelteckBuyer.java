package dev.selteck.client;

import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.screens.inventory.AbstractContainerScreen;
import net.minecraft.core.component.DataComponents;
import net.minecraft.network.chat.Component;
import net.minecraft.world.inventory.ClickType;
import net.minecraft.world.inventory.Slot;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.item.component.ItemLore;

import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public final class SelteckBuyer {
    private static long nextScan;
    private static long pendingSince;
    private static int pendingSlot = -1;
    private static String pendingFingerprint = "";
    private static long nextRefresh;
    private static final Pattern MONEY = Pattern.compile("\\$\\s*([0-9][0-9,]*)");

    private SelteckBuyer() {}

    public static void start(Minecraft mc) {
        if (mc.player == null || SelteckSettings.itemName.isBlank()) {
            SelteckSettings.status = "Укажи название предмета";
            return;
        }
        SelteckSettings.successfulPurchases = 0;
        SelteckSettings.running = true;
        SelteckSettings.status = "Поиск: " + SelteckSettings.itemName;
        mc.player.connection.sendCommand("ah search " + SelteckSettings.itemName.trim());
        long now = System.currentTimeMillis();
        nextScan = now;
        nextRefresh = now + Math.max(250, SelteckSettings.refreshIntervalMs);
        pendingSlot = -1;
    }

    public static void stop(String reason) {
        SelteckSettings.running = false;
        SelteckSettings.status = reason;
        pendingSlot = -1;
    }

    public static void tick(Minecraft mc) {
        if (!SelteckSettings.running || mc.player == null || mc.gameMode == null) return;
        long now = System.currentTimeMillis();

        if (pendingSlot >= 0) {
            if (now - pendingSince > 1800) {
                pendingSlot = -1;
            } else if (mc.player.containerMenu != null
                    && pendingSlot < mc.player.containerMenu.slots.size()) {
                ItemStack current = mc.player.containerMenu.slots.get(pendingSlot).getItem();
                if (current.isEmpty() || !fingerprint(current).equals(pendingFingerprint)) {
                    SelteckSettings.successfulPurchases++;
                    SelteckSettings.history.add(0, pendingFingerprint + " — покупка подтверждена");
                    pendingSlot = -1;
                    if (SelteckSettings.successfulPurchases >= parseInt(SelteckSettings.purchaseLimit, 1)) {
                        stop("Лимит покупок выполнен");
                        return;
                    }
                }
            }
        }

        if (now < nextScan || pendingSlot >= 0) return;
        nextScan = now + Math.max(0, SelteckSettings.purchaseDelayMs);
        if (!(mc.screen instanceof AbstractContainerScreen<?>)) {
            SelteckSettings.status = "Ожидание окна аукциона";
            return;
        }

        for (Slot slot : mc.player.containerMenu.slots) {
            ItemStack stack = slot.getItem();
            if (stack.isEmpty() || isShulker(stack)) continue;
            if (!matchesName(stack) || stack.getCount() < parseInt(SelteckSettings.minCount, 0)) continue;
            long price = readPrice(stack);
            if (price < 0 || price > parseLong(SelteckSettings.maxPrice, Long.MAX_VALUE)) continue;
            if (SelteckSettings.enchantedMode && !matchesEnchants(stack)) continue;
            if (SelteckSettings.enchantedMode && !matchesDurability(stack)) continue;

            pendingSlot = slot.index;
            pendingSince = now;
            pendingFingerprint = fingerprint(stack);
            SelteckSettings.status = "Проверяю покупку: " + stack.getHoverName().getString();
            mc.gameMode.handleInventoryMouseClick(mc.player.containerMenu.containerId,
                    slot.index, 0, ClickType.QUICK_MOVE, mc.player);
            return;
        }

        if (now >= nextRefresh) {
            // Re-issue the search command as the server-side auction refresh fallback.
            mc.player.connection.sendCommand("ah search " + SelteckSettings.itemName.trim());
            nextRefresh = now + Math.max(250, SelteckSettings.refreshIntervalMs);
            SelteckSettings.status = "Обновление поиска…";
        }
    }

    private static boolean matchesName(ItemStack stack) {
        String wanted = SelteckSettings.itemName.trim().toLowerCase(Locale.ROOT);
        return stack.getHoverName().getString().toLowerCase(Locale.ROOT).contains(wanted);
    }

    private static boolean isShulker(ItemStack stack) {
        String id = stack.getItem().toString().toLowerCase(Locale.ROOT);
        String name = stack.getHoverName().getString().toLowerCase(Locale.ROOT);
        return id.contains("shulker_box") || name.contains("шалкер") || name.contains("shulker");
    }

    private static long readPrice(ItemStack stack) {
        ItemLore lore = stack.get(DataComponents.LORE);
        if (lore == null) return -1;
        for (Component line : lore.lines()) {
            Matcher m = MONEY.matcher(line.getString());
            if (m.find()) {
                try { return Long.parseLong(m.group(1).replace(",", "")); }
                catch (NumberFormatException ignored) { return -1; }
            }
        }
        return -1;
    }

    private static boolean matchesEnchants(ItemStack stack) {
        String raw = SelteckSettings.enchantments.trim();
        if (raw.isEmpty()) return true;
        String tooltip = tooltipText(stack).toLowerCase(Locale.ROOT);
        for (String part : raw.split(",")) {
            String required = part.trim().toLowerCase(Locale.ROOT);
            if (!required.isEmpty() && !tooltip.contains(required)) return false;
        }
        return true;
    }

    private static boolean matchesDurability(ItemStack stack) {
        String required = SelteckSettings.durability.trim();
        if (required.isEmpty()) return true;
        String tooltip = tooltipText(stack).toLowerCase(Locale.ROOT);
        return tooltip.contains(required.toLowerCase(Locale.ROOT));
    }

    private static String tooltipText(ItemStack stack) {
        StringBuilder out = new StringBuilder(stack.getHoverName().getString());
        ItemLore lore = stack.get(DataComponents.LORE);
        if (lore != null) for (Component line : lore.lines()) out.append(' ').append(line.getString());
        return out.toString();
    }

    private static String fingerprint(ItemStack stack) {
        return stack.getHoverName().getString() + " x" + stack.getCount() + " [" + stack.getItem() + "]";
    }

    private static int parseInt(String value, int fallback) {
        try { return Integer.parseInt(value.trim()); } catch (Exception e) { return fallback; }
    }
    private static long parseLong(String value, long fallback) {
        try { return Long.parseLong(value.replace(",", "").trim()); } catch (Exception e) { return fallback; }
    }
}
