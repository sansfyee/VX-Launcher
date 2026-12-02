package vx.bridge.mixin;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Coerce;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
import vx.bridge.Outbox;
import vx.bridge.Unlocks;

@Mixin(targets = "net.minecraft.class_632", remap = false)
abstract class Updates {
    @Inject(method = "method_2861(Lnet/minecraft/class_2779;)V", at = @At("RETURN"))
    private void vx$completed(@Coerce Object packet, CallbackInfo callback) {
        List<String> ids = new ArrayList<>();
        for (Map.Entry<?, ?> entry : ((PacketView) packet).vx$getProgress().entrySet()) {
            if (((ProgressView) entry.getValue()).vx$isDone()) {
                ids.add(entry.getKey().toString());
            }
        }
        if (Outbox.submit(ids)) Unlocks.accept(ids, ((PacketView) packet).vx$isInitial());
    }
}
