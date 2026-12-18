package dev.selteck.client;

import net.minecraft.client.gui.GuiGraphics;
import net.minecraft.client.gui.components.Button;
import net.minecraft.client.gui.components.EditBox;
import net.minecraft.client.gui.screens.Screen;
import net.minecraft.network.chat.Component;

public final class SelteckScreen extends Screen {
    private EditBox name, price, count, limit, enchants, durability, delay, refresh;
    private int tab = 0;

    public SelteckScreen() { super(Component.literal("Selteck")); }

    @Override
    protected void init() {
        int left = width / 2 - 190;
        int top = height / 2 - 125;
        addRenderableWidget(Button.builder(Component.literal("Покупка"), b -> { tab = 0; rebuild(); })
                .bounds(left, top, 90, 22).build());
        addRenderableWidget(Button.builder(Component.literal("С чарами"), b -> { tab = 1; rebuild(); })
                .bounds(left + 96, top, 100, 22).build());
        addRenderableWidget(Button.builder(Component.literal("История"), b -> { tab = 2; rebuild(); })
                .bounds(left + 202, top, 82, 22).build());
        addRenderableWidget(Button.builder(Component.literal("Настройки"), b -> { tab = 3; rebuild(); })
                .bounds(left + 290, top, 90, 22).build());

        if (tab == 0 || tab == 1) {
            name = field(left, top + 48, 240, "Название предмета", SelteckSettings.itemName);
            price = field(left + 250, top + 48, 130, "Макс. цена", SelteckSettings.maxPrice);
            count = field(left, top + 94, 115, "Мин. стек (0 = любой)", SelteckSettings.minCount);
            limit = field(left + 125, top + 94, 115, "Кол-во покупок", SelteckSettings.purchaseLimit);
            if (tab == 1) {
                enchants = field(left, top + 140, 380, "Чары через запятую, например Острота 7", SelteckSettings.enchantments);
                durability = field(left, top + 184, 180, "Прочность (точное совпадение)", SelteckSettings.durability);
            }
            addRenderableWidget(Button.builder(Component.literal(SelteckSettings.running ? "Остановить" : "Запустить"),
                    b -> {
                        saveFields();
                        if (SelteckSettings.running) SelteckBuyer.stop("Остановлено пользователем");
                        else SelteckBuyer.start(net.minecraft.client.Minecraft.getInstance());
                        rebuild();
                    }).bounds(left, top + (tab == 1 ? 220 : 150), 120, 26).build());
        } else if (tab == 3) {
            delay = field(left, top + 58, 160, "Задержка покупки, мс", String.valueOf(SelteckSettings.purchaseDelayMs));
            refresh = field(left + 180, top + 58, 160, "Интервал обновления, мс", String.valueOf(SelteckSettings.refreshIntervalMs));
            addRenderableWidget(Button.builder(Component.literal("Сохранить"), b -> {
                SelteckSettings.purchaseDelayMs = Math.max(0, parse(delay.getValue(), 100));
                SelteckSettings.refreshIntervalMs = Math.max(250, parse(refresh.getValue(), 1000));
                SelteckSettings.status = "Настройки применены";
            }).bounds(left, top + 112, 120, 24).build());
        }
    }

    private EditBox field(int x, int y, int w, String hint, String value) {
        EditBox box = new EditBox(font, x, y, w, 20, Component.literal(hint));
        box.setHint(Component.literal(hint));
        box.setValue(value == null ? "" : value);
        addRenderableWidget(box);
        return box;
    }

    private void saveFields() {
        if (name != null) SelteckSettings.itemName = name.getValue();
        if (price != null) SelteckSettings.maxPrice = price.getValue();
        if (count != null) SelteckSettings.minCount = count.getValue();
        if (limit != null) SelteckSettings.purchaseLimit = limit.getValue();
        if (enchants != null) SelteckSettings.enchantments = enchants.getValue();
        if (durability != null) SelteckSettings.durability = durability.getValue();
        SelteckSettings.enchantedMode = tab == 1;
    }

    private void rebuild() {
        saveFields();
        clearWidgets();
        init();
    }

    @Override
    public void render(GuiGraphics g, int mouseX, int mouseY, float partialTick) {
        renderBackground(g, mouseX, mouseY, partialTick);
        int x = width / 2 - 205, y = height / 2 - 145;
        g.fill(x, y, x + 410, y + 290, 0xF0141420);
        g.fill(x, y, x + 410, y + 3, 0xFF8A5CFF);
        g.drawString(font, "SELTECK", x + 16, y + 14, 0xFFFFFFFF, false);
        g.drawString(font, "Auction automation", x + 105, y + 15, 0xFFAAA5BA, false);
        g.drawString(font, "Статус: " + SelteckSettings.status, x + 16, y + 258, 0xFFBDB6D8, false);
        g.drawString(font, "Покупок: " + SelteckSettings.successfulPurchases, x + 16, y + 274, 0xFF8F80C7, false);
        if (tab == 2) {
            int yy = y + 55;
            for (int i = 0; i < Math.min(9, SelteckSettings.history.size()); i++) {
                g.drawString(font, SelteckSettings.history.get(i), x + 18, yy, 0xFFE0DDED, false);
                yy += 18;
            }
        }
        super.render(g, mouseX, mouseY, partialTick);
    }

    private static int parse(String value, int fallback) {
        try { return Integer.parseInt(value.trim()); } catch (Exception e) { return fallback; }
    }

    @Override
    public boolean isPauseScreen() { return false; }
}
