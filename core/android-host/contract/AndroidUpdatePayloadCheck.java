package com.lamtools.sunday.core;

import java.io.ByteArrayInputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.Set;
import kotlin.Unit;

/** Runs the compiled AndroidRelease payload policy on a JVM with no Android device or internet. */
public final class AndroidUpdatePayloadCheck {
    private static void require(boolean ok) {
        if (!ok) throw new AssertionError("APK payload contract failed");
    }

    private static void rejected(Runnable check) {
        try { check.run(); }
        catch (IllegalArgumentException | IllegalStateException expected) { return; }
        throw new AssertionError("Unexpectedly accepted a bad APK payload");
    }

    public static void main(String[] args) throws Exception {
        byte[] good = new byte[] {1, 12, 32, 79, 0};
        String digest = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(good));
        AndroidRelease release = new AndroidRelease("0.1.7", 1135L, 26, Set.of("arm64-v8a"), "", good.length, digest, "");
        require(release.compatible(26, new String[] {"arm64-v8a"}));
        require(!release.compatible(25, new String[] {"arm64-v8a"}));
        require(!release.compatible(36, new String[] {"x86_64"}));
        Path tmp = Files.createTempFile("sunday-apk-fixture-", ".bin");
        try {
            release.copyChecked(new ByteArrayInputStream(good), tmp.toFile(), () -> true, n -> Unit.INSTANCE);
            require(MessageDigest.isEqual(good, Files.readAllBytes(tmp)));
            rejected(() -> release.copyChecked(new ByteArrayInputStream(new byte[] {1, 12, 32, 79, 1}), tmp.toFile(),
                () -> true, n -> Unit.INSTANCE));
            rejected(() -> release.copyChecked(new ByteArrayInputStream(new byte[] {1, 12, 32, 79}), tmp.toFile(),
                () -> true, n -> Unit.INSTANCE));
            rejected(() -> release.copyChecked(new ByteArrayInputStream(new byte[] {1, 12, 32, 79, 0, 1}), tmp.toFile(),
                () -> true, n -> Unit.INSTANCE));
            rejected(() -> release.copyChecked(new ByteArrayInputStream(good), tmp.toFile(), () -> false, n -> Unit.INSTANCE));
            System.out.println("Android APK compatibility, SHA-256, exact size and cancel: 8 assertions passed.");
        } finally {
            Files.deleteIfExists(tmp);
        }
    }
}
