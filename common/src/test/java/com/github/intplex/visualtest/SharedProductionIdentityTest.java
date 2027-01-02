package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.objectweb.asm.Opcodes.ACC_PUBLIC;
import static org.objectweb.asm.Opcodes.ACC_STATIC;
import static org.objectweb.asm.Opcodes.ACC_SUPER;
import static org.objectweb.asm.Opcodes.F_APPEND;
import static org.objectweb.asm.Opcodes.F_SAME;
import static org.objectweb.asm.Opcodes.ICONST_0;
import static org.objectweb.asm.Opcodes.ICONST_1;
import static org.objectweb.asm.Opcodes.ICONST_2;
import static org.objectweb.asm.Opcodes.INTEGER;
import static org.objectweb.asm.Opcodes.IRETURN;
import static org.objectweb.asm.Opcodes.ISTORE;
import static org.objectweb.asm.Opcodes.V21;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.objectweb.asm.ClassWriter;
import org.objectweb.asm.Label;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;

class SharedProductionIdentityTest {
    @TempDir Path temporary;

    @Test
    void directoryAndJarCompareCommonBytesIndependentlyOfToolAndLoaderMetadata() throws Exception {
        Path classes = temporary.resolve("classes");
        Path main = classes.resolve("com/github/intplex/TerrariumExpanded.class");
        Files.createDirectories(main.getParent());
        Files.write(
                main,
                sampleClass("com/github/intplex/TerrariumExpanded", false, 1, "annotation", 10));
        Path terrain = classes.resolve("com/github/intplex/earth/terrain/Sample.class");
        Files.createDirectories(terrain.getParent());
        Files.write(
                terrain,
                sampleClass("com/github/intplex/earth/terrain/Sample", false, 1, "annotation", 10));
        Path tool = classes.resolve("com/github/intplex/visualtest/Tool.class");
        Files.createDirectories(tool.getParent());
        Files.write(tool, new byte[] {7});
        Files.writeString(classes.resolve("fabric.mod.json"), "loader metadata");
        var directory = SharedProductionIdentity.capture(classes);
        assertEquals(2, directory.get("classes").getAsInt());
        Path jar = temporary.resolve("common.jar");
        try (var archive = new ZipOutputStream(Files.newOutputStream(jar))) {
            for (Path path : new Path[] {terrain, main}) {
                archive.putNextEntry(
                        new ZipEntry(classes.relativize(path).toString().replace('\\', '/')));
                archive.write(Files.readAllBytes(path));
                archive.closeEntry();
            }
            archive.putNextEntry(new ZipEntry("fabric.mod.json"));
            archive.write(new byte[] {99});
            archive.closeEntry();
        }
        assertEquals(directory, SharedProductionIdentity.capture(jar));
        Files.write(tool, new byte[] {100});
        assertEquals(directory, SharedProductionIdentity.capture(classes));
        Files.write(
                terrain,
                sampleClass("com/github/intplex/earth/terrain/Sample", false, 2, "annotation", 10));
        assertNotEquals(directory, SharedProductionIdentity.capture(classes));
    }

    @Test
    void aMissingCommonAnchorCannotEstablishProductionCodeIdentity() throws Exception {
        assertThrows(java.io.IOException.class, () -> SharedProductionIdentity.capture(temporary));
    }

    @Test
    void verifierFrameRepresentationNormalizesWhileCodeAndMetadataChangesRemainVisible()
            throws Exception {
        String name = "com/github/intplex/TerrariumExpanded";
        byte[] first = sampleClass(name, false, 1, "annotation", 10);
        byte[] frameOnly = sampleClass(name, true, 1, "annotation", 10);
        assertFalse(java.util.Arrays.equals(first, frameOnly));
        assertArrayEquals(
                SharedProductionIdentity.canonicalClass(first),
                SharedProductionIdentity.canonicalClass(frameOnly));
        byte[] canonical = SharedProductionIdentity.canonicalClass(first);
        for (byte[] changed :
                new byte[][] {
                    sampleClass(name, false, 2, "annotation", 10),
                    sampleClass(name, false, 1, "changed-annotation", 10),
                    sampleClass(name, false, 1, "annotation", 11)
                }) {
            assertFalse(
                    java.util.Arrays.equals(
                            canonical, SharedProductionIdentity.canonicalClass(changed)));
        }
        Path root = temporary.resolve("frame-variant"), path = root.resolve(name + ".class");
        Files.createDirectories(path.getParent());
        Files.write(path, first);
        var before = SharedProductionIdentity.capture(root);
        Files.write(path, frameOnly);
        var after = SharedProductionIdentity.capture(root);
        assertEquals(before.get("sha256"), after.get("sha256"));
        assertNotEquals(before.get("rawSha256"), after.get("rawSha256"));
        assertEquals("common-loaded-class-bytes-v1", after.get("rawPolicy").getAsString());
    }

    private static byte[] sampleClass(
            String name, boolean extendedFrame, int result, String annotation, int line) {
        ClassWriter writer = new ClassWriter(0);
        writer.visit(V21, ACC_PUBLIC | ACC_SUPER, name, null, "java/lang/Object", null);
        writer.visitSource("Control.java", "retained source debug metadata");
        var marker = writer.visitAnnotation("Lexample/Marker;", true);
        marker.visit("value", annotation);
        marker.visitEnd();
        var method = writer.visitMethod(ACC_PUBLIC | ACC_STATIC, "value", "()I", null, null);
        method.visitCode();
        Label begin = new Label(), frame = new Label(), end = new Label();
        method.visitLabel(begin);
        method.visitLineNumber(line, begin);
        method.visitInsn(ICONST_0);
        method.visitVarInsn(ISTORE, 0);
        method.visitLabel(frame);
        if (extendedFrame) {
            method.visitFrame(F_APPEND, 1, new Object[] {INTEGER}, 0, null);
        } else {
            method.visitFrame(F_SAME, 0, null, 0, null);
        }
        method.visitInsn(result == 1 ? ICONST_1 : ICONST_2);
        method.visitInsn(IRETURN);
        method.visitLabel(end);
        method.visitLocalVariable("dead", "I", null, frame, end, 0);
        method.visitMaxs(1, 1);
        method.visitEnd();
        writer.visitEnd();
        return writer.toByteArray();
    }
}
