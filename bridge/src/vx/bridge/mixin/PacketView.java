package vx.bridge.mixin;

import java.util.Map;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Invoker;

@Mixin(targets = "net.minecraft.class_2779", remap = false)
public interface PacketView {
    @Invoker("method_11924") boolean vx$isInitial();
    @Invoker("method_11927") Map<?, ?> vx$getProgress();
}
