import type { LamToolsTransport, TransportRequest } from '@/transport'

// user:“易用/美观/简洁”+(展厅可验证 Office 翻页和原件按钮，示例完全留在内存)。
export function createOfficePreviewSample() {
  const stream = [
    'BT /F1 22 Tf 50 745 Td (Project budget) Tj ET',
    'BT /F1 12 Tf 50 710 Td (December 2026) Tj ET',
    '0.7 G 50 679 m 545 679 l S',
    'BT /F1 12 Tf 50 655 Td (Item) Tj 375 0 Td (Amount) Tj ET',
    'BT /F1 12 Tf 50 619 Td (Design & research) Tj 375 0 Td (1,200) Tj ET',
    'BT /F1 12 Tf 50 583 Td (Production) Tj 375 0 Td (800) Tj ET',
    '0.7 G 50 557 m 545 557 l S',
    'BT /F1 12 Tf 50 532 Td (Total) Tj 375 0 Td (2,000) Tj ET',
  ].join('\n') + '\n'
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
    `<< /Length ${stream.length} >>\nstream\n${stream}endstream`,
  ]
  let pdf = '%PDF-1.4\n'
  const offsets = objects.map((body, index) => {
    const offset = pdf.length
    pdf += `${index + 1} 0 obj\n${body}\nendobj\n`
    return offset
  })
  const xref = pdf.length
  pdf += 'xref\n0 6\n0000000000 65535 f \n'
  for (const offset of offsets) pdf += `${String(offset).padStart(10, '0')} 00000 n \n`
  const bytes = new TextEncoder().encode(pdf + `trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`)
  const id = 'office-example'
  const transport = {
    async request(request: TransportRequest) {
      const range = request.kind === 'http' && request.headers?.Range?.match(/^bytes=(\d+)-(\d+)$/)
      if (!range || request.kind !== 'http' || request.path !== `/library/office/${id}.pdf`) {
        return { status: 404, headers: {}, body: new Uint8Array() }
      }
      const [start, end] = range.slice(1).map(Number)
      return { status: 206, headers: { 'Content-Range': `bytes ${start}-${end}/${bytes.length}` }, body: bytes.slice(start, end + 1) }
    },
  } as unknown as LamToolsTransport
  return { id, size: bytes.length, transport }
}
