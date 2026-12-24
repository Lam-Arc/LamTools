# Ordinary transfer file picker path regression

Run the pure JVM regression from the repository root with Kotlin/JVM and Java 17:

    kotlinc core/android-host/android-src/com/lamtools/sunday/core/OrdinaryFilePaths.kt core/android-host/tests/OrdinaryFilePathsTest.kt -include-runtime -d ordinary-picker-test.jar
    java -jar ordinary-picker-test.jar

The test creates real filesystem links in a temporary directory. Windows must
allow symbolic-link creation (e.g. Developer Mode); no link tests are skipped.
It checks canonical path equivalence across an ancestor alias, rejection of
links at and below the transfer cache, traversal/shape checks, and reporting
validation, launch and copy errors without exposing the private source path.