plugins {
    id("com.android.application")
    kotlin("android")
    kotlin("plugin.compose")
    kotlin("plugin.serialization")
    kotlin("kapt")
}

val studyAssets = tasks.register<Copy>("collectStudyAssets") {
    from(rootProject.file("../qt_desktop/assets/words.tsv"))
    from(rootProject.file("../web")) { include("writing-guide.json", "writing-tasks.json", "listening-manifest.json", "dicts-catalog.json") }
    from(rootProject.file("../frontend/src")) { include("cet4ListeningCues.json", "cet6ListeningCues.json") }
    into(layout.buildDirectory.dir("generated/studyAssets"))
}

android {
    namespace = "io.github.dkvkvk.verbafolio"
    compileSdk = 35
    defaultConfig {
        applicationId = namespace
        minSdk = 26
        targetSdk = 35
        // Keep repeated CI builds of the same version installable in order.
        versionCode = 30800 + providers.environmentVariable("VERBA_ANDROID_BUILD_NUMBER")
            .map { it.toInt() }.getOrElse(0)
        versionName = "3.8.0"
    }
    buildTypes.getByName("release") {
        ndk.abiFilters += "arm64-v8a"
        isMinifyEnabled = true
        isShrinkResources = true
        proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
    }
    val signingValues = listOf("ANDROID_KEYSTORE_PATH", "ANDROID_KEYSTORE_PASSWORD",
        "ANDROID_KEYSTORE_ALIAS", "ANDROID_KEYSTORE_KEY_PASSWORD").map { providers.environmentVariable(it).orNull }
    if (signingValues.all { !it.isNullOrBlank() }) {
        signingConfigs.create("production") {
            storeFile = file(signingValues[0]!!)
            storePassword = signingValues[1]
            keyAlias = signingValues[2]
            keyPassword = signingValues[3]
        }
        buildTypes.getByName("release") { signingConfig = signingConfigs.getByName("production") }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
    testOptions.unitTests {
        isIncludeAndroidResources = true
        all {
            it.maxHeapSize = "3g"
            it.systemProperty("robolectric.dependency.repo.url", "https://repo.maven.apache.org/maven2")
        }
    }
    sourceSets.getByName("main").assets.srcDir(layout.buildDirectory.dir("generated/studyAssets"))
}

tasks.named("preBuild").configure { dependsOn(studyAssets) }

kotlin { jvmToolchain(17) }

dependencies {
    implementation(platform("androidx.compose:compose-bom:2025.05.01"))
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material3.adaptive:adaptive:1.1.0")
    implementation("androidx.compose.material:material-icons-core")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.9.0")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.9.0")
    implementation("androidx.room:room-runtime:2.7.1")
    implementation("androidx.room:room-ktx:2.7.1")
    kapt("androidx.room:room-compiler:2.7.1")
    implementation("androidx.media3:media3-exoplayer:1.6.1")
    implementation("androidx.media3:media3-session:1.6.1")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.8.1")
    implementation("androidx.work:work-runtime-ktx:2.10.1")
    testImplementation("androidx.work:work-testing:2.10.1")
    testImplementation("junit:junit:4.13.2")
    testImplementation("com.squareup.okhttp3:mockwebserver:4.12.0")
    testImplementation("org.robolectric:robolectric:4.14.1")
    testImplementation("androidx.compose.ui:ui-test-junit4")
    debugImplementation("androidx.compose.ui:ui-test-manifest")
}
