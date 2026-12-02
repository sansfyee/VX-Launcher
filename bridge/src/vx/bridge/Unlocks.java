package vx.bridge;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.io.IOException;
import java.io.Reader;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import net.minecraft.class_2561;
import net.minecraft.class_310;
import net.minecraft.class_370;

/** Egy indításhoz tartozó feloldások. A kliens játékszálán használjuk. */
public final class Unlocks {
    private static JsonObject available;
    private Unlocks() {}

    public static void accept(List<String> completed, boolean initial) {
        if (!Boolean.getBoolean("vx.achievement.toasts") || completed.isEmpty()) return;
        if (available == null) {
            Path file = Path.of(System.getProperty("vx.achievement.outbox"), "jutalmak.json");
            try (Reader reader = Files.newBufferedReader(file)) {
                available = JsonParser.parseReader(reader).getAsJsonObject();
            } catch (IOException | RuntimeException ex) {
                available = new JsonObject();
                System.err.println("VX: a jutalomlista nem olvasható.");
            }
        }
        String message = consume(available, completed, initial);
        if (message != null) {
            class_370.method_27024(class_310.method_1551().method_1566(),
                class_370.class_371.field_2218, class_2561.method_43470("VX · Teljesítmény feloldva"),
                class_2561.method_43470(message));
        }
    }

    static String consume(JsonObject rewards, List<String> completed, boolean initial) {
        int count = 0, xp = 0;
        String name = "";
        for (String id : completed) {
            if (!rewards.has(id)) continue;
            JsonArray reward = rewards.remove(id).getAsJsonArray();
            if (initial) continue;
            count++;
            name = reward.get(0).getAsString();
            xp += reward.get(1).getAsInt();
        }
        if (count == 0) return null;
        return (count == 1 ? name : count + " teljesítmény") + "  ·  +" + xp + " VX XP";
    }
}
