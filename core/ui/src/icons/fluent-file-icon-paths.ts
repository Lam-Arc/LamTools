import { baseName, fileExtension, NATIVE_MIME } from '@/preview/route'

// (颜色之外，以不同轮廓和符号区分类型；未识别的后缀显示问号页)。
// Artwork lives on a 32-unit grid. The shared paper has a clear 18×15 field below the dog-ear.
const sheet = (color: string, d: string, extensions = '') => ({ color, d, extensions })
export const fileArt = {
  drive: sheet('#96a7bc', 'M7 21H16'),
  optical: sheet('#96a7bc', 'M22 9L26 5M18 13L14 17'),
  folder: sheet('#f7ba47', 'M3 10h26v5H3z'),
  application: sheet('#4387ec', 'M3 11H29M7 7H7.2M11 7H11.2M12 16L9 19L12 22M20 16L23 19L20 22M17 15L15 23', 'exe com scr app appimage'),
  library: sheet('#7589b5', 'M16 11L23 15V23L16 27L9 23V15ZM9 15L16 19L23 15M16 19V27', 'dll pyd ocx sys cpl lib dylib so a o class wasm vxd ko'),
  package: sheet('#bb784e', 'M8 15L16 11L24 15V23L16 27L8 23ZM8 15L16 19L24 15M16 19V27M12 13L20 17V20', 'msi msix msp apk apks aab ipa appx appxbundle msixbundle deb rpm pkg cab nupkg whl jar vsix crx xpi'),
  disc: sheet('#617d94', 'M23 19A7 7 0 1 0 9 19A7 7 0 1 0 23 19ZM18 19A2 2 0 1 0 14 19A2 2 0 1 0 18 19M19 16L20 15M13 22L12 23', 'iso img dmg cue vhd vhdx vmdk qcow qcow2 vdi toast nrg'),
  shortcut: sheet('#248fbc', 'M9 25C9 18 12 16 18 16V12L24 18L18 24V20C13 20 11 21 9 25Z', 'lnk url webloc desktop alias'),
  pdf: sheet('#e44942', 'M10 25C7 23 20 20 22 21C26 24 19 24 16 17C13 9 19 10 16 18C14 23 11 27 10 25Z', 'pdf pdfa xps oxps ofd'),
  document: sheet('#377ce1', 'M9 13H17M9 17H23M9 21H23M9 25H18', 'doc docx docm dot dotx wps wpt odt ott rtf pages hwp'),
  spreadsheet: sheet('#189765', 'M9 13H23V25H9ZM9 17H23M9 21H23M14 17V25', 'xls xlsx xlsm xlsb xlt xltx ods ots et numbers dif'),
  table: sheet('#219984', 'M9 13H12M17 13H23M9 18H12M17 18H23M9 23H12M17 23H23', 'csv tsv parquet feather jsonl ndjson'),
  presentation: sheet('#df6436', 'M8 13H24M9 13V22H23V13M16 22V26M12 26H20M12 19L15 16L18 19L20 17', 'ppt pptx pptm pot potx pps ppsx odp dps keynote'),
  ebook: sheet('#b77736', 'M16 15Q13 12 8 13V24Q13 23 16 26Q19 23 24 24V13Q19 12 16 15V25', 'epub mobi azw azw3 kfx djvu fb2 chm cbz cbr'),
  archive: sheet('#9863ce', 'M14 10H16M16 13H18M14 16H16M16 19H18M14 21H18L19 26H13Z', 'zip rar 7z tar gz gzip bz bz2 lz lz4 xz zst tgz tbz tbz2 txz lzma z arj ace sit sitx cpio br z01 001'),
  text: sheet('#6f91ae', 'M11 13H21M16 13V22M13 22H19M9 26H23', 'txt text log nfo out readme info rst tex org adoc diff patch lrc'),
  markdown: sheet('#436a91', 'M8 24V14L12 20L16 14V24M22 14V24M19 21L22 24L25 21', 'md markdown mdx mdown mkd rmd'),
  image: sheet('#219ebb', 'M8 25L14 17L18 22L21 19L25 25ZM22 14A1.5 1.5 0 1 0 19 14A1.5 1.5 0 1 0 22 14', 'jpg jpeg jpe jfif png gif webp avif heic heif bmp tif tiff jp2 apng jxl tga dds exr hdr dng raw arw nef cr2 cr3 rw2 orf raf'),
  icon: sheet('#8b67d2', 'M16 11L18 16L24 17L20 21L21 26L16 23L11 26L12 21L8 17L14 16Z', 'ico icl cur ani icns'),
  vector: sheet('#dc7644', 'M16 12L23 20L19 25H13L9 20L16 12V18M16 19H16.1M13 26H19', 'svg svgz ai eps cdr emf wmf afdesign'),
  design: sheet('#4964bd', 'M8 16L16 12L24 16L16 20ZM8 20L16 24L24 20M11 25L16 27L21 25', 'psd psb xcf kra sketch fig xd afphoto indd idml clip procreate'),
  video: sheet('#8d5ace', 'M9 12H23V26H9ZM9 16H12M9 22H12M20 16H23M20 22H23M15 17L18 19L15 21Z', 'mp4 mkv mov webm avi mpg mpeg wmv flv f4v 3gp 3g2 m4v m2ts vob ogv rmvb rm asf mxf'),
  audio: sheet('#dc538a', 'M14 23V14L23 12V21M14 17L23 15M14 23C14 20 8 21 8 24C8 27 14 26 14 23ZM23 21C23 18 17 19 17 22C17 25 23 24 23 21Z', 'wav mp3 m4a aac flac ogg oga opus ape wma aiff aif alac dts ac3 amr weba caf au mka mid midi mod'),
  playlist: sheet('#ca5683', 'M9 13H22M9 17H17M9 21H14M18 20L24 23L18 26Z', 'm3u m3u8 pls wpl asx'),
  subtitle: sheet('#6c6fbd', 'M8 13H24V23H15L11 26V23H8ZM11 17H16M19 17H21M11 20H13M16 20H21', 'srt ass ssa vtt sub idx smi sbv sup'),
  model: sheet('#cb6b3f', 'M9 16L16 12L23 16L16 20ZM9 16V23L16 27L23 23V16M16 20V27M16 12V16', 'blend blend1 obj fbx gltf glb 3ds stl 3mf ply c4d ztl skp dae max abc usd usda usdc usdz'),
  cad: sheet('#258999', 'M16 12L9 25H23ZM16 18V25M11 21H21', 'dwg dxf step stp igs iges fcstd sldprt sldasm kicad_pcb kicad_sch pcb sch gbr gerber'),
  font: sheet('#82649e', 'M8 25L14 12L20 25M11 21H17M19 16H24M21.5 16V21', 'ttf ttc otf otc woff woff2 eot fon bdf pfb'),
  code: sheet('#198fa0', 'M13 15L8 19L13 23M19 15L24 19L19 23M17 12L15 26', 'c cpp cxx cc h hpp hxx m mm swift cs go rs java kt kts scala groovy lua php rb r pl vue svelte dart vb asm fs fsx clj ex exs pas sol gradle ipynb'),
  javascript: sheet('#bd8714', 'M14 13V22C14 26 8 26 8 22M23 15C21 11 16 14 18 17C19 19 24 19 23 23C22 26 17 25 17 23', 'js cjs mjs jsx'),
  typescript: sheet('#317ac2', 'M8 14H15M11.5 14V25M23 15C21 11 16 14 18 17C19 19 24 19 23 23C22 26 17 25 17 23', 'ts tsx cts mts'),
  python: sheet('#3574a1', 'M9 21V17H17M13 17V13H20V20H12V25H20V20H23V17M16 14H16.1M17 23H17.1', 'py pyw pyc pyo pyi pyx'),
  json: sheet('#a77a30', 'M13 12C9 12 14 19 8 19C14 19 9 26 13 26M19 12C23 12 18 19 24 19C18 19 23 26 19 26M16 17H16.1M16 22H16.1', 'json jsonc json5 geojson webmanifest'),
  web: sheet('#3377cc', 'M23 19A7 7 0 1 0 9 19A7 7 0 1 0 23 19M9 19H23M16 12Q10 19 16 26Q22 19 16 12', 'html htm xhtml xml xsl xslt css less sass scss styl asp aspx jsp'),
  terminal: sheet('#536585', 'M9 14L15 19L9 24M17 24H23', 'ps1 psd1 psm1 cmd bat sh zsh fish bash vbs vbe ahk reg command'),
  settings: sheet('#6f8095', 'M9 14H23M9 19H23M9 24H23M13 12V16M19 17V21M15 22V26', 'ini conf config cfg toml yaml yml env properties editorconfig lock gitignore gitattributes npmrc rc plist inf manifest'),
  database: sheet('#397baf', 'M9 15C9 11 23 11 23 15C23 19 9 19 9 15V23C9 27 23 27 23 23V15M9 19C9 23 23 23 23 19', 'db db3 sql sqlite sqlite3 mdb accdb dbf duckdb bak mdf rdb'),
  binary: sheet('#657290', 'M10 13H13V18H10ZM18 14L20 13V18M11 22L13 21V26M18 21H21V26H18Z', 'bin dat pak data safetensors gguf onnx pt pth npy npz h5'),
  key: sheet('#ac7d31', 'M17 17A4 4 0 1 0 12 20L18 26L22 22L19 19L17 21L15 19Z', 'pem key crt cer pfx p12 p7b p7s pub der asc gpg sig jks'),
  envelope: sheet('#247fb2', 'M8 14H24V25H8ZM8 14L16 20L24 14', 'eml msg emlx pst mbox oft'),
  calendar: sheet('#c25161', 'M9 14H23V26H9ZM9 18H23M13 12V16M19 12V16M13 22H14M18 22H19', 'ics ical vcal'),
  unknown: sheet('#7e8b9d', 'M12 16C12 11 20 11 20 16C20 19 16 18 16 21M16 25H16.1'),
}
export type FileIcon = keyof typeof fileArt
const types = new Map<string, FileIcon>()
for (const name of Object.keys(fileArt) as FileIcon[]) {
  for (const ext of fileArt[name].extensions.split(' ')) if (ext) types.set(ext, name)
}

export function fileIcon(path: string, kind = '', directory = false): FileIcon {
  if (kind === 'drive' || kind === 'optical') return kind
  if (directory || kind === 'folder') return 'folder'
  const ext = fileExtension(path) || baseName(path).toLowerCase().replace(/^\./, '')
  if ((ext === 'ts' || ext === 'mts') && kind === 'video') return 'video'
  const exact = types.get(ext)
  if (exact) return exact
  const family = kind && kind !== 'other' ? kind : NATIVE_MIME[ext]?.split('/')[0]
  return family && Object.prototype.hasOwnProperty.call(fileArt, family) ? family as FileIcon : 'unknown'
}
