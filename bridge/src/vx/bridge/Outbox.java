package vx.bridge;

import java.nio.file.*;
import java.util.List;
import java.util.UUID;
import java.io.IOException;

public final class Outbox {
    private Outbox() {}

    public static boolean submit(List<String> completed) {
        String target = System.getProperty("vx.achievement.outbox");
        if (target == null || completed.isEmpty()) return false;
        Path folder = Path.of(target);
        Path pending = null;
        try {
            Files.createDirectories(folder);
            pending = Files.createTempFile(folder, "vx-", ".tmp");
            Files.write(pending, completed);
            Path ready = folder.resolve(UUID.randomUUID() + ".vx");
            try {
                Files.move(pending, ready, StandardCopyOption.ATOMIC_MOVE);
            } catch (AtomicMoveNotSupportedException ex) {
                Files.move(pending, ready);
            }
            return true;
        } catch (IOException ex) {
            System.err.println("VX Achievement Bridge: helyi írási hiba: " + ex.getMessage());
            return false;
        } finally {
            if (pending != null) {
                try { Files.deleteIfExists(pending); } catch (IOException ignored) {}
            }
        }
    }
}
