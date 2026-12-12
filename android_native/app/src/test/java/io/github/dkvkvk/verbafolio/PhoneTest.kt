package io.github.dkvkvk.verbafolio

import android.graphics.Bitmap
import androidx.core.view.drawToBitmap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.lifecycle.ViewModelProvider
import io.github.dkvkvk.verbafolio.ui.FolioModel
import org.junit.*
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File

// Robolectric does not launch AndroidX Startup's provider on every host.
class TestApp : android.app.Application(), androidx.work.Configuration.Provider {
    override val workManagerConfiguration get() = androidx.work.Configuration.Builder().build()
}

@RunWith(RobolectricTestRunner::class)
@Config(application = TestApp::class, sdk = [34], qualifiers = "zh-rCN-w390dp-h844dp-port-xhdpi")
@GraphicsMode(GraphicsMode.Mode.NATIVE)
class PhoneTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()
    private val model get() = ViewModelProvider(compose.activity)[FolioModel::class.java]

    private fun capture(name: String) {
        val output = File("build/reports/screens/$name.png")
        output.parentFile!!.mkdirs()
        compose.waitForIdle()
        val bitmap = compose.runOnIdle { compose.activity.window.decorView.drawToBitmap() }
        output.outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
        Assert.assertTrue(bitmap.width > 0 && bitmap.height > 0)
    }

    @Test fun browseAndManageWithoutTheBank() {
        capture("today")
        compose.onNodeWithText("真题").performClick()
        compose.waitUntil(15000) { model.papers.value.isNotEmpty() }
        compose.onNodeWithText("真题文库").assertIsDisplayed()
        capture("catalog")
        compose.onNodeWithText("离线管理").performClick()
        compose.waitUntil(15000) { model.library.resources.value.isNotEmpty() }
        compose.onNodeWithText("全部真题与题图").assertIsDisplayed()
        capture("offline")
    }
}
