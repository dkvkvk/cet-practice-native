package io.github.dkvkvk.verbafolio

import android.graphics.Bitmap
import androidx.core.view.drawToBitmap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.lifecycle.ViewModelProvider
import androidx.work.testing.WorkManagerTestInitHelper
import androidx.work.testing.SynchronousExecutor
import io.github.dkvkvk.verbafolio.ui.*
import io.github.dkvkvk.verbafolio.domain.*
import androidx.compose.ui.geometry.Offset
import org.junit.*
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.Robolectric
import org.robolectric.Shadows
import org.robolectric.RuntimeEnvironment
import io.github.dkvkvk.verbafolio.data.ListeningService
import android.content.ComponentName
import android.content.Intent
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File

// Robolectric does not launch AndroidX Startup's provider on every host.
class TestApp : android.app.Application() {
    private val case = java.util.UUID.randomUUID().toString()
    override fun getFilesDir() = File(super.getFilesDir(), case).apply { mkdirs() }
    override fun getDatabasePath(name: String) = File(File(filesDir, "db").apply { mkdirs() }, name)
    override fun getSharedPreferences(name: String?, mode: Int) =
        super.getSharedPreferences(if (name == "folio") "$name-$case" else name, mode)

    override fun onCreate() {
        super.onCreate()
        // Keep screen tests local and independent, including hosts that reuse test data directories.
        deleteDatabase("folio-learning.db")
        val manifest = File(filesDir, "study-assets/listening-manifest.json")
        manifest.parentFile!!.mkdirs()
        assets.open("listening-manifest.json").use { source -> manifest.outputStream().use { source.copyTo(it) } }
        WorkManagerTestInitHelper.initializeTestWorkManager(this, androidx.work.Configuration.Builder()
            .setExecutor(SynchronousExecutor()).setTaskExecutor(SynchronousExecutor()).build())
    }
}

@RunWith(RobolectricTestRunner::class)
@Config(application = TestApp::class, sdk = [34], qualifiers = "zh-rCN-w390dp-h844dp-port-xhdpi")
@GraphicsMode(GraphicsMode.Mode.NATIVE)
class PhoneTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()
    private val model get() = ViewModelProvider(compose.activity)[FolioModel::class.java]

    @After fun closeWorkManager() {
        compose.activityRule.scenario.close()
        WorkManagerTestInitHelper.closeWorkDatabase()
    }

    private fun capture(name: String, sheet: Boolean = false) {
        val output = File("build/reports/screens/$name.png")
        output.parentFile!!.mkdirs()
        compose.waitForIdle()
        val bitmap = compose.runOnIdle {
            val base = compose.activity.window.decorView.drawToBitmap()
            if (sheet) {
                val dialog = checkNotNull(org.robolectric.shadows.ShadowDialog.getLatestDialog().window)
                dialog.decorView.draw(android.graphics.Canvas(base))
            }
            base
        }
        output.outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
        Assert.assertTrue(bitmap.width > 0 && bitmap.height > 0)
    }

    private fun studio(wide: Boolean) {
        compose.onNodeWithText("真题").performClick()
        compose.onNodeWithText("写译专项").performClick()
        compose.waitUntil(15000) { compose.onAllNodesWithTag("studio-task-0").fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithTag("studio-task-0").performClick()
        compose.onNodeWithTag("studio-draft").performTextReplacement("A student who finishes a laboratory class at nine often has a simple problem. Where can she find a quiet desk and a warm meal?\n\nI propose that our university open an evening study room beside the library.")
        compose.onNodeWithText("高分表达").performScrollTo().assertIsDisplayed()
        capture(if (wide) "tablet-writing" else "phone-writing")
        compose.onNodeWithText("保存稿件").performScrollTo().performClick()
        compose.onNodeWithText("完成与复盘").performScrollTo().performClick()
        compose.onNodeWithText("记录自评").performScrollTo().performClick()
        compose.onNodeWithText("历史趋势",substring=true).assertExists()
    }
    @Test fun phoneStudio() = studio(false)
    @Test @Config(qualifiers = "zh-rCN-w1280dp-h800dp-land-mdpi")
    fun tabletStudio() = studio(true)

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
        compose.onNodeWithText("听力").performClick()
        compose.onNodeWithText("全选").performClick()
        Assert.assertEquals(76, model.library.resources.value.count { it.id.endsWith(".m4a") })
        val pending = model.library.resources.value.count { it.id.endsWith(".m4a") && !it.ready }
        capture("bulk-listening")
        Assert.assertTrue(pending >= 75)
        compose.onNodeWithText("下载 $pending 项", substring = true).assertExists().assertIsDisplayed()
        compose.onNodeWithText("词书").performClick()
        compose.onNodeWithText("全选").performClick()
        capture("bulk-dictionaries")
        compose.onNodeWithText("下载 12 项", substring = true).assertExists().assertIsDisplayed()
    }

    private fun openPart(id: String = "cloze", number: Int = 26) {
        val key = "cet4-2025-12-1"
        val source = File("../.tooling/fixtures/content/papers/$key.json")
        Assume.assumeTrue(source.isFile)
        val file = File(model.getApplication<android.app.Application>().filesDir, "papers-sections-1/$key.json")
        file.parentFile!!.mkdirs()
        source.copyTo(file, overwrite = true)
        compose.runOnIdle { model.open(checkNotNull(model.repository.header(key)), "$key:$id:$number") }
        compose.waitUntil(15000) { model.paper.value != null || model.failedPaper.value != null }
        compose.waitForIdle()
        Assert.assertEquals(id, model.part.value)
    }

    @Test fun offlineWritingImageCanBeMagnifiedAndDismissed() {
        val key = "1998-kaoyan-historical"
        val image = "d53f27f88fc028ce0fb938207b8596cd92cc931d260940b5fdc222e67529bf50.jpg"
        val base = File("../.tooling/fixtures/content")
        Assume.assumeTrue(File(base, "papers/$key.json").isFile)
        val cache = File(model.getApplication<android.app.Application>().filesDir, "papers-sections-1")
        cache.mkdirs()
        File(base, "papers/$key.json").copyTo(File(cache, "$key.json"), overwrite = true)
        File(base, "images/$image").copyTo(File(cache, image), overwrite = true)
        compose.runOnIdle { model.open(checkNotNull(model.repository.header(key)), "$key:writing:36") }
        compose.waitUntil(15000) { model.paper.value != null }
        compose.waitUntil(15000) { compose.onAllNodesWithContentDescription("真题附图").fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithContentDescription("真题附图").performScrollTo().performClick()
        compose.onNodeWithText("放大").performClick()
        compose.onNodeWithText("还原").assertIsDisplayed()
        compose.onNodeWithContentDescription("放大的真题附图").assertIsDisplayed()
        capture("question-image", sheet = true)
        compose.onNodeWithText("关闭").performClick()
        compose.onNodeWithTag("draft").performScrollTo().assertIsDisplayed()
    }

    @Test fun phoneReadingDragSwipeAndRedo() {
        openPart()
        compose.onNodeWithText("第 26 题").assertIsDisplayed()
        val pager = compose.onNodeWithTag("questions")
        val first = compose.onNodeWithTag("option-26-A")
        val second = compose.onNodeWithTag("option-26-B")
        Assert.assertEquals(first.fetchSemanticsNode().boundsInRoot.top, second.fetchSemanticsNode().boundsInRoot.top, 2f)
        first.performClick()
        compose.onNodeWithText("选词填空  1/10").assertIsDisplayed()
        capture("reading")
        pager.performTouchInput { swipeLeft() }
        compose.onNodeWithText("第 27 题").assertIsDisplayed()
        compose.onNodeWithTag("option-27-A").assertIsNotEnabled().assertTextContains("· 26", substring = true)
        val height = pager.fetchSemanticsNode().boundsInRoot.height
        compose.onNodeWithTag("handle").performTouchInput { swipe(center, center - Offset(0f, 280f)) }
        compose.waitForIdle()
        Assert.assertTrue(pager.fetchSemanticsNode().boundsInRoot.height > height)
        capture("answer-card")
        compose.onNodeWithContentDescription("收藏本题").performClick()
        compose.onNodeWithText("判分").performClick()
        compose.onNodeWithText("确认提交").performClick()
        compose.waitUntil(12000) { model.graded.value.contains("cloze") && Review.mistakes(model.archive.value).isNotEmpty() }
        compose.onNodeWithContentDescription("返回").performClick()
        compose.onNodeWithText("复习").performClick()
        compose.onNodeWithText("重做").assertIsDisplayed()
        capture("review")
        compose.onNodeWithText("重做").performClick()
        compose.waitUntil(12000) { model.paper.value != null }
        compose.onNodeWithText("错题重做").assertIsDisplayed()
        compose.onNodeWithText("正确答案", substring = true).assertDoesNotExist()
        compose.onNodeWithTag("option-26-C").performClick()
        compose.waitUntil(12000) { Review.mistakes(model.archive.value).singleOrNull()?.mastered == true }
        Assert.assertEquals("A", model.draftChoices.value.values.single())
        compose.onNodeWithContentDescription("返回").performClick()
        compose.onNodeWithText("收藏").performClick()
        compose.onNodeWithText("打开原题").performClick()
        compose.waitUntil(12000) { model.paper.value != null }
        compose.onNodeWithText("第 27 题").assertIsDisplayed()
    }

    @Test fun writingPersistsWhenSwitchingAndReopening() {
        openPart("writing", 1)
        val field = compose.onNodeWithTag("draft")
        field.performScrollTo().performTextInput("I enjoyed reading.")
        compose.waitUntil(12000) { model.archive.value.obj("web_records").rows("compositions").isNotEmpty() }
        capture("writing")
        compose.onNodeWithText("选词填空", substring = true).performClick()
        compose.onNodeWithTag("option-26-B").performClick()
        compose.runOnIdle { model.choosePart("writing") }
        compose.onNodeWithTag("draft").assertTextContains("I enjoyed reading.")
        compose.onNodeWithContentDescription("返回").performClick()
        compose.runOnIdle { model.resumePaper() }
        compose.waitUntil(12000) { model.paper.value != null }
        compose.onNodeWithTag("draft").assertTextContains("I enjoyed reading.")
        Assert.assertEquals("B", model.draftChoices.value.values.single())
    }

    @Test @Config(qualifiers = "zh-rCN-w1280dp-h800dp-land-mdpi")
    fun tabletSplitScreen() {
        compose.runOnIdle { model.appearance("moss", "dark") }
        openPart("cloze", 34)
        compose.onNodeWithText("第 34 题").assertIsDisplayed()
        compose.onNodeWithTag("handle").assertDoesNotExist()
        val pager = compose.onNodeWithTag("questions")
        Assert.assertTrue(pager.fetchSemanticsNode().boundsInRoot.left > 450f)
        capture("tablet-reading")
        pager.performTouchInput { swipeLeft() }
        compose.onNodeWithText("第 35 题").assertIsDisplayed()
        compose.runOnIdle { model.choosePart("matching") }
        compose.onNodeWithText("第 36 题").assertIsDisplayed()
        capture("tablet-matching")
    }

    @Test @Config(qualifiers = "zh-rCN-w360dp-h740dp-port-xhdpi")
    fun smallScreenWordsAndSpelling() {
        compose.onNodeWithText("背词").performClick()
        compose.waitUntil(12000) { model.bookWords.value.isNotEmpty() }
        compose.onNodeWithText("显示释义").performClick()
        capture("vocabulary")
        compose.onNodeWithText("记得").performClick()
        compose.waitUntil(12000) { !model.reviewing.value }
        compose.onNodeWithText("下一词").performClick()
        compose.onNodeWithText("拼写").performClick()
        compose.onNode(hasSetTextAction()).performTextInput("advnce")
        compose.onNodeWithText("核对拼写").performClick()
        compose.waitUntil(12000) { Vocabulary.mistakes(model.archive.value.obj("snapshot")).size == 1 }
        compose.onNodeWithText("正确拼写 · advance").assertIsDisplayed()
        capture("spelling")
        compose.onNodeWithText("错词 1").performScrollTo().performClick()
        compose.waitUntil(12000) { compose.onAllNodesWithText("显示释义").fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithText("显示释义").performClick()
        compose.onNodeWithText("记得").performClick()
        compose.waitUntil(12000) { Vocabulary.mistakes(model.archive.value.obj("snapshot")).isEmpty() }
    }

    @Test @Config(qualifiers = "zh-rCN-w412dp-h915dp-port-xhdpi")
    fun listeningLayoutAndSeekControls() {
        val app = RuntimeEnvironment.getApplication()
        val service = Robolectric.buildService(ListeningService::class.java).create()
        val component = ComponentName(app, ListeningService::class.java)
        val intent = Intent("androidx.media3.session.MediaSessionService").setComponent(component)
        Shadows.shadowOf(app).setComponentNameAndServiceForBindService(component, service.get().onBind(intent))
        val audio = File("../.tooling/cet4-2025-12-set1.m4a")
        if (audio.isFile) {
            val track = model.assets.manifest.tracks.values.single { it.filename == audio.name }
            audio.copyTo(model.assets.audioFile(track), overwrite = true)
        }
        try {
            openPart("listening", 1)
            compose.waitUntil(15000) { model.track.value != null }
            compose.onNodeWithText("精听").assertIsDisplayed()
            if (audio.isFile) {
                compose.waitUntil(15000) { model.player.state.value.ready }
                Assert.assertEquals(1369025L.toDouble(), model.player.state.value.duration.toDouble(), 500.0)
                compose.onNodeWithText("已离线").assertExists()
            }
            capture("listening")
            compose.onNodeWithText("精听").performClick()
            compose.onNodeWithText("1.25×").performClick()
            Assert.assertEquals(1.25f, model.player.state.value.speed)
            capture("precision", sheet = true)
            if (audio.isFile) {
                compose.runOnIdle { model.player.seek(42000) }
                compose.waitUntil(8000) { model.player.state.value.position in 41500..42500 }
                compose.onNodeWithText("设 A").performClick()
                compose.onNodeWithText("+3 秒").performClick()
                compose.waitUntil(8000) { model.player.state.value.position >= 44500 && model.player.state.value.ready }
                compose.onNodeWithText("设 B").performClick()
                Assert.assertTrue(model.player.state.value.b - model.player.state.value.a in 2500..3500)
                compose.onNodeWithText("清除复读").performClick()
                Assert.assertEquals(-1L, model.player.state.value.b)
            }
            compose.onNodeWithText("逐句听写").performClick()
            compose.onNodeWithText("查看原句").performScrollTo().performClick()
            compose.onNodeWithText("收起原句").assertIsDisplayed()
            capture("dictation", sheet = true)
            compose.onNodeWithText("下一句").performClick()
            compose.onNodeWithText("第 2 /", substring = true).assertExists()
        } finally {
            compose.runOnIdle { model.player.close() }
            service.destroy()
        }
    }

    @Test @Config(qualifiers = "zh-rCN-w600dp-h900dp-port-mdpi")
    fun mediumScreen() {
        compose.onNodeWithText("真题").performClick()
        compose.onNodeWithText("真题文库").assertIsDisplayed()
        capture("medium-catalog")
        openPart("matching", 36)
        compose.onNodeWithTag("handle").assertIsDisplayed()
        capture("medium-matching")
    }
}
