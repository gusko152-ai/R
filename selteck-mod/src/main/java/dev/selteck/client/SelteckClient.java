package dev.selteck.client;

import com.mojang.blaze3d.platform.InputConstants;
import dev.selteck.Selteck;
import net.minecraft.client.KeyMapping;
import net.minecraft.client.Minecraft;
import net.minecraftforge.api.distmarker.Dist;
import net.minecraftforge.client.event.RegisterKeyMappingsEvent;
import net.minecraftforge.event.TickEvent;
import net.minecraftforge.eventbus.api.listener.SubscribeEvent;
import net.minecraftforge.fml.common.Mod;
import net.minecraftforge.fml.event.lifecycle.FMLClientSetupEvent;
import net.minecraftforge.common.MinecraftForge;
import org.lwjgl.glfw.GLFW;

@Mod.EventBusSubscriber(modid = Selteck.MOD_ID, bus = Mod.EventBusSubscriber.Bus.MOD, value = Dist.CLIENT)
public final class SelteckClient {
    public static KeyMapping OPEN_MENU;

    @SubscribeEvent
    public static void registerKeys(RegisterKeyMappingsEvent event) {
        OPEN_MENU = new KeyMapping("key.selteck.open", InputConstants.Type.KEYSYM,
                GLFW.GLFW_KEY_U, KeyMapping.Category.MISC);
        event.register(OPEN_MENU);
    }

    @Mod.EventBusSubscriber(modid = Selteck.MOD_ID, value = Dist.CLIENT)
    public static final class ForgeEvents {
        @SubscribeEvent
        public static void clientTick(TickEvent.ClientTickEvent.Post event) {
            Minecraft mc = Minecraft.getInstance();
            if (OPEN_MENU != null && OPEN_MENU.consumeClick() && mc.player != null) {
                mc.setScreen(new SelteckScreen());
            }
            SelteckBuyer.tick(mc);
        }
    }
}
