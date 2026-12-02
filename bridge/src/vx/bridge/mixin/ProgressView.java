package vx.bridge.mixin;

import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Invoker;

@Mixin(targets = "net.minecraft.class_167", remap = false)
public interface ProgressView {
    @Invoker("method_740") boolean vx$isDone();
}
