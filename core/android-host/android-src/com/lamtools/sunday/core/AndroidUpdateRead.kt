package com.lamtools.sunday.core

import java.io.IOException
import java.io.InputStream
import kotlin.math.min

/** One verified byte stream over bounded HTTP responses. The caller still verifies the whole APK. */
internal class AndroidUpdateRead(
    private val size: Long,
    private val chunkBytes: Int = 8 * 1024 * 1024,
    private val open: (start: Long, end: Long) -> Part,
) : InputStream() {
    internal data class Part(val stream: InputStream, val end: Long)
    private var part: Part? = null
    private var position = 0L

    init {
        require(size > 0L && chunkBytes > 0)
    }

    override fun read(): Int {
        val one = ByteArray(1)
        return if (read(one, 0, 1) == -1) -1 else one[0].toInt() and 255
    }

    override fun read(buffer: ByteArray, offset: Int, length: Int): Int {
        require(offset >= 0 && length >= 0 && offset <= buffer.size - length)
        if (length == 0) return 0
        if (position >= size) return -1
        var problem: IOException? = null
        // Reopen at the precise consumed offset at most once for any failed read.
        repeat(2) {
            if (part?.let { position > it.end } == true) close()
            try {
                if (part == null) {
                    part = open(position, min(position + chunkBytes - 1, size - 1))
                    val end = part!!.end
                    require(end in position until size)
                }
                val active = part!!
                val count = active.stream.read(buffer, offset, min(length.toLong(), active.end - position + 1).toInt())
                if (count <= 0) throw IOException("APK response ended before the accepted range")
                position += count
                return count
            } catch (error: IOException) {
                problem = error
                close()
            }
        }
        throw checkNotNull(problem)
    }

    override fun close() {
        val previous = part
        part = null
        runCatching { previous?.stream?.close() }
    }
}
