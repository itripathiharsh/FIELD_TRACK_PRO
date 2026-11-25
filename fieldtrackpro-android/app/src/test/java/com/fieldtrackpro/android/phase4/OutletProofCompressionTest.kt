package com.fieldtrackpro.android.phase4

import android.app.Application
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import androidx.test.core.app.ApplicationProvider
import com.fieldtrackpro.android.ui.screens.proof.PayloadResult
import com.fieldtrackpro.android.ui.screens.proof.buildPayload
import com.fieldtrackpro.android.utils.OutletProofRules
import com.fieldtrackpro.android.utils.ProofFix
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File
import java.io.FileOutputStream
import kotlin.random.Random

/** 3.4: a 12 MP camera photo is compressed for upload while the original is kept until the upload succeeds. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], application = Application::class)
class OutletProofCompressionTest {
    private val context: Application = ApplicationProvider.getApplicationContext()

    /** A busy (hard to compress) 4000x3000 camera-like JPEG. */
    private fun cameraJpeg(): File {
        val bmp = Bitmap.createBitmap(4000, 3000, Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        val rnd = Random(42)
        val p = Paint()
        repeat(4000) {
            p.color = Color.rgb(rnd.nextInt(256), rnd.nextInt(256), rnd.nextInt(256))
            val x = rnd.nextInt(4000).toFloat(); val y = rnd.nextInt(3000).toFloat()
            c.drawRect(x, y, x + rnd.nextInt(10, 200), y + rnd.nextInt(10, 200), p)
        }
        val f = File(OutletProofRulesDir(), "raw_${System.nanoTime()}.jpg")
        FileOutputStream(f).use { bmp.compress(Bitmap.CompressFormat.JPEG, 92, it) }
        bmp.recycle()
        return f
    }

    private fun OutletProofRulesDir() = File(context.filesDir, "outlet_proofs").also { it.mkdirs() }

    @Test fun largePhotoIsCompressedBelowTarget_originalKept() {
        val raw = cameraJpeg()
        val rawSize = raw.length()
        val fix = ProofFix(28.6, 77.2, 8f, 0L, false)
        val r = buildPayload(context, raw, fix, System.currentTimeMillis(), "c1", "Shop")
        assertTrue(r is PayloadResult.Ok)
        val payload = (r as PayloadResult.Ok).payload
        val upload = File(payload.photoPath!!)
        assertTrue("upload ${upload.length()} B", upload.length() <= OutletProofRules.TARGET_UPLOAD_BYTES)
        val o = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(upload.absolutePath, o)
        assertTrue(maxOf(o.outWidth, o.outHeight) <= OutletProofRules.MAX_LONG_EDGE_PX)
        // the original camera file is preserved (moved, not deleted) until the upload succeeds
        assertNotNull(payload.originalPath)
        val original = File(payload.originalPath!!)
        assertTrue(original.isFile)
        assertEquals(rawSize, original.length())
        assertTrue(payload.idempotencyKey!!.isNotBlank())
    }
}
