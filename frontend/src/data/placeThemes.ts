import type { Place } from '../types/place'

export interface PlaceTheme {
  emoji: string
  color: string
  accent: string
  tagline: string
}

const CITY_THEMES: Record<string, PlaceTheme> = {
  北京: { emoji: '🏯', color: '#8f3f3a', accent: '#d8a84e', tagline: '红墙、胡同与秋天的银杏' },
  南京: { emoji: '🏛️', color: '#4f5d75', accent: '#c9a66b', tagline: '城墙、梧桐与六朝烟水' },
  苏州: { emoji: '🪷', color: '#3d6b5a', accent: '#d7c4a1', tagline: '园林、评弹与一碗苏面' },
  上海: { emoji: '🌃', color: '#2f4058', accent: '#e0b25c', tagline: '弄堂、江风与不夜的灯' },
  杭州: { emoji: '🌊', color: '#3f6d78', accent: '#c7d9c1', tagline: '西湖、龙井与一场细雨' },
  武汉: { emoji: '🌉', color: '#4c6475', accent: '#e0a64b', tagline: '长江、大桥与热干面' },
  成都: { emoji: '🐼', color: '#3d6650', accent: '#d6b56d', tagline: '茶馆、火锅与慢下来的下午' },
  重庆: { emoji: '🌶️', color: '#7b3b34', accent: '#e0a33c', tagline: '山城、江雾与麻辣夜色' },
  西安: { emoji: '🏰', color: '#7a4a32', accent: '#c9a35d', tagline: '城墙、雁塔与一碗泡馍' },
  长沙: { emoji: '🍜', color: '#8a3f37', accent: '#e0b052', tagline: '湘江、夜市与一碗米粉' },
  南昌: { emoji: '🏙️', color: '#4a5f6c', accent: '#d3b36b', tagline: '赣江、滕王阁与瓦罐汤' },
  吉安: { emoji: '🌾', color: '#4d6843', accent: '#d5bb76', tagline: '井冈山、庐陵与赣中稻香' },
  宜昌: { emoji: '⛰️', color: '#3f6259', accent: '#cfb978', tagline: '三峡、江水和山城台阶' },
  萍乡: { emoji: '⛏️', color: '#5b5145', accent: '#c9a565', tagline: '武功山、煤矿与湘赣边界' },
  广州: { emoji: '🥟', color: '#7c4c35', accent: '#d9b45e', tagline: '早茶、骑楼与珠江夜风' },
  深圳: { emoji: '🌆', color: '#30536a', accent: '#7fc4b2', tagline: '海岸、天际线与年轻的城' },
  厦门: { emoji: '🌴', color: '#2f6a63', accent: '#e1c16e', tagline: '海风、鼓浪屿与凤凰木' },
  香港: { emoji: '🌉', color: '#384b5d', accent: '#d6a94f', tagline: '维港、霓虹与茶餐厅' },
  澳门: { emoji: '🎲', color: '#6d4a3c', accent: '#d8b86a', tagline: '老街、葡挞与海风' },
  台北: { emoji: '🏮', color: '#5c4b45', accent: '#d6a85d', tagline: '夜市、巷弄与一场小雨' },
  京都: { emoji: '⛩️', color: '#7d3f3a', accent: '#c9a45c', tagline: '鸟居、苔庭与鸭川的晚风' },
  东京: { emoji: '🗼', color: '#3f4b5f', accent: '#d9a95f', tagline: '电车、街角与深夜食堂' },
  大阪: { emoji: '🐙', color: '#7b4439', accent: '#e0b45c', tagline: '章鱼烧、商店街与笑声' },
  巴黎: { emoji: '🥐', color: '#5b4f63', accent: '#d9b878', tagline: '塞纳河、面包香与旧书摊' },
  纽约: { emoji: '🗽', color: '#3b4b5d', accent: '#d8b25d', tagline: '地铁、天际线与街角咖啡' },
  伦敦: { emoji: '🎡', color: '#46505d', accent: '#c9b284', tagline: '雾、红色巴士与泰晤士河' },
  罗马: { emoji: '🏛️', color: '#7a5a3e', accent: '#d9b56f', tagline: '石墙、喷泉与夕阳' },
  曼谷: { emoji: '🛕', color: '#7a5a35', accent: '#e0bd5e', tagline: '寺庙、河船与夜市烟火' },
  新加坡: { emoji: '🦁', color: '#3b6259', accent: '#d9b45c', tagline: '雨树、组屋与辣椒螃蟹' },
}

const FALLBACKS: PlaceTheme[] = [
  { emoji: '📍', color: '#3f6650', accent: '#d6b56d', tagline: '把走过的地方，留在这里' },
  { emoji: '🧭', color: '#4b5d6c', accent: '#d3b16b', tagline: '一次出发，一段自己的地图' },
  { emoji: '📷', color: '#5b5148', accent: '#d8b977', tagline: '照片替我们记住了那一天' },
  { emoji: '🌿', color: '#4a6a4f', accent: '#d7c18a', tagline: '路上的风和光，都还在' },
]

function hash(value: string): number {
  let result = 0
  for (let index = 0; index < value.length; index += 1) result = (result * 31 + value.charCodeAt(index)) >>> 0
  return result
}

export function getPlaceTheme(place: Pick<Place, 'name' | 'city' | 'region' | 'country'>): PlaceTheme {
  const candidates = [place.city, place.name, place.region, place.country].filter(Boolean) as string[]
  for (const candidate of candidates) {
    if (CITY_THEMES[candidate]) return CITY_THEMES[candidate]
  }
  return FALLBACKS[hash(candidates.join('|')) % FALLBACKS.length]
}

export const SOUVENIR_EMOJIS = ['📍', '🏯', '🏛️', '⛩️', '🏔️', '🌊', '🌉', '🐼', '🦁', '🌶️', '🍜', '🍵', '🥐', '📷', '🎁', '🧸', '🏺', '🧭', '🌾', '🌙']

const CITY_MOTIFS: Record<string, string[]> = {
  北京: ['🏯', '🍂', '🫖'],
  南京: ['🏛️', '🌳', '🪷'],
  苏州: ['🪷', '🎋', '🍵'],
  上海: ['🌃', '🚃', '🥟'],
  杭州: ['🌊', '🍵', '🪷'],
  武汉: ['🌉', '🍜', '🚢'],
  成都: ['🐼', '🍵', '🌶️'],
  重庆: ['🌶️', '🚡', '🌉'],
  西安: ['🏰', '🍜', '🏮'],
  长沙: ['🍜', '🌶️', '🎆'],
  广州: ['🥟', '🏮', '🌴'],
  深圳: ['🌆', '🌊', '🚇'],
  厦门: ['🌴', '🌊', '⛵'],
  京都: ['⛩️', '🍵', '🎋'],
  东京: ['🗼', '🚃', '🍣'],
  巴黎: ['🥐', '🎨', '🌉'],
  纽约: ['🗽', '🚕', '🌃'],
}

export function getPlaceMotifs(place: Pick<Place, 'name' | 'city' | 'region' | 'country'>): string[] {
  const candidates = [place.city, place.name, place.region, place.country].filter(Boolean) as string[]
  for (const candidate of candidates) {
    if (CITY_MOTIFS[candidate]) return CITY_MOTIFS[candidate]
  }
  const theme = getPlaceTheme(place)
  return [theme.emoji, '📍', '📷']
}
