import groovy.json.JsonSlurper
import java.nio.file.Files
import java.nio.file.LinkOption
import java.time.Instant

// Finish queued/interrupted capture receipts after the owning game JVM exits.
return { File runDirectory, Map reviewSession, Closure writeJson ->
    def root = runDirectory.toPath().toRealPath()
    def sessions = root.resolve('capture-sessions')
    if (!Files.isDirectory(sessions, LinkOption.NOFOLLOW_LINKS)) {
        return 0
    }
    if (sessions.toRealPath() != sessions) {
        throw new IOException('Capture sessions escaped the owning run')
    }
    int finalized = 0
    Files.list(sessions).withCloseable { directories ->
        directories.sorted().forEach { directory ->
            def id = directory.fileName.toString()
            if (!(id ==~ /[a-z0-9][a-z0-9-]{0,79}/) ||
                    !Files.isDirectory(directory, LinkOption.NOFOLLOW_LINKS)) {
                return
            }
            if (directory.toRealPath() != directory) {
                throw new IOException('Capture session escaped the owning run')
            }
            def requestFile = directory.resolve('request.json')
            if (!Files.isRegularFile(requestFile, LinkOption.NOFOLLOW_LINKS)) {
                return
            }
            def receiptFile = directory.resolve('receipt.json')
            Map receipt = [:]
            if (Files.exists(receiptFile, LinkOption.NOFOLLOW_LINKS)) {
                if (!Files.isRegularFile(receiptFile, LinkOption.NOFOLLOW_LINKS)) {
                    throw new IOException('Capture receipt is not a regular owned file')
                }
                try {
                    def parsed = new JsonSlurper().parse(receiptFile.toFile())
                    if (parsed instanceof Map) {
                        receipt.putAll(parsed)
                    }
                } catch (Exception failure) {
                    // A malformed partial record remains available for diagnosis.
                    Files.copy(receiptFile, directory.resolve('receipt-invalid-before-finalize.json'))
                    receipt.previousReceiptReadFailure = failure.toString()
                }
                if (receipt.terminal == true) {
                    return
                }
            }
            boolean accepted = receipt.reasonCode == 'accepted' || receipt.acceptedAt != null
            def requested
            try {
                requested = new JsonSlurper().parse(requestFile.toFile())
            } catch (Exception ignored) {
                requested = null
            }
            def normalStop = reviewSession.state == 'stopped'
            receipt.putAll([
                schemaVersion: 1, parentRunId: reviewSession.parentRunId,
                activeTestId: reviewSession.activeTestId, requestId: id, captureSessionId: id,
                requested: requested, terminal: true,
                status: accepted ? 'incomplete' : (normalStop ? 'unsupported' : 'incomplete'),
                reasonCode: accepted || !normalStop ? 'owning-process-exited' : 'session-stopped',
                failureCategory: 'capture', completedAt: Instant.now().toString(),
                reason: accepted ? 'The owning GameTest exited before this accepted capture completed.' : 'The owning test stopped before this queued request was accepted.',
                finalizedBy: 'gradle_finalizer_after_jvm_exit'
            ])
            if (requested instanceof Map && requested.captureId instanceof String) {
                receipt.captureId = requested.captureId
            }
            // Metadata from an interrupted operation is not proof of a complete PNG.
            receipt.remove('image')
            writeJson(receiptFile.toFile(), receipt)
            def manifestFile = directory.resolve('manifest.json')
            Map manifest = [:]
            if (Files.isRegularFile(manifestFile, LinkOption.NOFOLLOW_LINKS)) {
                try {
                    def parsed = new JsonSlurper().parse(manifestFile.toFile())
                    if (parsed instanceof Map) {
                        manifest.putAll(parsed)
                    }
                } catch (Exception ignored) {
                    // Preserve receipt finalization even when partial metadata cannot be read.
                }
            } else if (Files.exists(manifestFile, LinkOption.NOFOLLOW_LINKS)) {
                throw new IOException('Capture manifest is not a regular owned file')
            }
            manifest.putAll([schemaVersion: 1, parentRunId: receipt.parentRunId, activeTestId: receipt.activeTestId,
                requestId: id, captureSessionId: id, status: receipt.status, reasonCode: receipt.reasonCode,
                finishedAt: receipt.completedAt, finalizedBy: receipt.finalizedBy, captureCompletionVerified: false])
            writeJson(manifestFile.toFile(), manifest)
            finalized++
        }
    }
    return finalized
}
