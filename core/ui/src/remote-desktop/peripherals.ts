const detailPages = ['mouse', 'peripheral-keyboard', 'gamepad'] as const
export type PeripheralPage = (typeof detailPages)[number]

export function isPeripheralPage(page: string): page is PeripheralPage {
  return detailPages.some(value => value === page)
}
