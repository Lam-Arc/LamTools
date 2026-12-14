package com.lamtools.sunday.core

/** This variant intentionally has no native CrossDesk classes or remote capability. */
internal object CrossDeskManagedOwner {
  @Suppress("UNUSED_PARAMETER")
  fun create(selection: CrossDeskUiOwner.Selection, target: String): CrossDeskUiOwner.PreparedOwner? = null
}
