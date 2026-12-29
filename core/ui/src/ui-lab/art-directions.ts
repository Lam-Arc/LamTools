import { SUNDAY_LIGHT_THEME, SUNDAY_DARK_THEME, type ThemeData } from '@/helpers/theme'

export const artDirections = [
  { id:'none', label:'Sunday 原版', material:'none', dark:false },
  { id:'nocturne', label:'玄境 Nocturne', material:'none', dark:true },
  { id:'atelier', label:'素庭 Atelier', material:'none', dark:false },
  { id:'archive', label:'纸本 Archive', material:'paper', dark:false },
  { id:'orbital', label:'夜航 Orbital', material:'brushed', dark:true },
  { id:'celadon', label:'云釉 Celadon', material:'ceramic', dark:false },
] as const
export type ArtDirection = typeof artDirections[number]
type Palette = {backdrop:string;main:string;composer:string;control:string;ink:string;controlInk:string;muted:string}
const colors:Record<Exclude<ArtDirection['id'],'none'>,{light:Palette;dark:Palette}> = {
  nocturne:{
    light:{backdrop:'#D5D6D8',main:'#F3F3F0',composer:'#FAFAF7',control:'#242930',ink:'#272A30',controlInk:'#FFFFFF',muted:'#666D77'},
    dark:{backdrop:'#0D1015',main:'#12161F',composer:'#1C2028',control:'#E3E7EB',ink:'#F0F2F5',controlInk:'#161C24',muted:'#ADB6C4'},
  },
  atelier:{
    light:{backdrop:'#E0D9CC',main:'#F7F2E8',composer:'#FFFCF5',control:'#302D28',ink:'#292721',controlInk:'#FFFCF5',muted:'#766D60'},
    dark:{backdrop:'#201D19',main:'#29251F',composer:'#332E27',control:'#E7D8BA',ink:'#F1E8D7',controlInk:'#302A21',muted:'#BEB09D'},
  },
  archive:{
    light:{backdrop:'#DAD1C0',main:'#F5F0E5',composer:'#FBF7EE',control:'#37322B',ink:'#2D2A25',controlInk:'#F9F5EB',muted:'#807668'},
    dark:{backdrop:'#211C19',main:'#2C2620',composer:'#393127',control:'#DFD1B7',ink:'#F0E7D5',controlInk:'#302820',muted:'#ACA18E'},
  },
  orbital:{
    light:{backdrop:'#C1CAD1',main:'#E5E9EC',composer:'#F2F5F6',control:'#26333B',ink:'#202D35',controlInk:'#F5FAFA',muted:'#637783'},
    dark:{backdrop:'#0A1016',main:'#131E27',composer:'#202D37',control:'#C3E7E8',ink:'#E4EBEF',controlInk:'#13262D',muted:'#809BA8'},
  },
  celadon:{
    light:{backdrop:'#CDD9D9',main:'#EEF3F1',composer:'#F7FAF9',control:'#325A59',ink:'#263F40',controlInk:'#F6FFFC',muted:'#6F8987'},
    dark:{backdrop:'#112322',main:'#1B302D',composer:'#28413D',control:'#C4DDD0',ink:'#E1F1E9',controlInk:'#233933',muted:'#8EAAA1'},
  }
}
export function artisticTheme(direction:ArtDirection,dark:boolean):ThemeData {
  const base=dark?SUNDAY_DARK_THEME:SUNDAY_LIGHT_THEME
  if(direction.id==='none')return base
  const p=colors[direction.id][dark?'dark':'light']
  const stop=(color:string)=>[{color,position:0}]
  return {...base,
    backdropStops:stop(p.backdrop),backdropText:p.ink,
    mainStops:stop(p.main),mainText:p.ink,
    composerStops:stop(p.composer),composerText:p.ink,
    controlStops:stop(p.control),controlText:p.controlInk,processIconColor:p.muted,
  }
}
