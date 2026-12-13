import java.nio.file.AccessDeniedException
import java.nio.file.FileSystemException
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.nio.file.StandardOpenOption

// Gradle-only atomic publication before startup or after the game JVM exits.
return { File target, String content ->
    def temporary = target.toPath().resolveSibling(
        target.name + '.' + UUID.randomUUID() + '.partial'
    )
    try {
        Files.writeString(temporary, content, StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE)
        long deadline = System.nanoTime() + java.util.concurrent.TimeUnit.SECONDS.toNanos(10)
        while (true) {
            try {
                Files.move(
                    temporary,
                    target.toPath(),
                    StandardCopyOption.ATOMIC_MOVE,
                    StandardCopyOption.REPLACE_EXISTING
                )
                break
            } catch (IOException failure) {
                def reason = failure instanceof FileSystemException
                    ? failure.reason?.toLowerCase(Locale.ROOT)
                    : null
                boolean sharing = failure instanceof AccessDeniedException ||
                    reason?.contains('used by another process') ||
                    reason?.contains('sharing violation')
                if (!sharing || System.nanoTime() >= deadline) {
                    throw failure
                }
                Thread.sleep(25)
            }
        }
    } finally {
        Files.deleteIfExists(temporary)
    }
}
