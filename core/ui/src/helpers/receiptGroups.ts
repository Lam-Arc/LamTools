/** Presentation only: keep original order, boundaries and stable receipt IDs. */
export function groupAdjacentReceipts<M extends { id: string }, R>(
  messages: readonly M[], getReceipt: (id: string) => R | undefined,
): { message: M; receipts: { id: string; receipt: R }[] | null }[] {
  const rows: { message: M; receipts: { id: string; receipt: R }[] | null }[] = []
  for (const message of messages) {
    const receipt = getReceipt(message.id)
    if (receipt === undefined) {
      rows.push({ message, receipts: null })
      continue
    }
    const previous = rows[rows.length - 1]
    const entry = { id: message.id, receipt }
    if (previous?.receipts) previous.receipts.push(entry)
    else rows.push({ message, receipts: [entry] })
  }
  return rows
}
