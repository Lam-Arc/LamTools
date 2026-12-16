package com.lamtools.sunday.core

/** No arbitrary paths; the manifest shares just the updater's cache subdirectory. */
class AndroidUpdateProvider : androidx.core.content.FileProvider()
