export const PEXELS_HOME = 'https://www.pexels.com';

export interface PhotoCreditModel {
  photographer: string;
  photographerUrl: string;
  photoUrl: string;
}

function cleanName(value: string | undefined): string {
  const text = (value ?? '').replace(/\s+/g, ' ').trim();
  if (!text || text.length > 80) return '';
  if (/[\u0000-\u001f<>]/.test(text)) return '';
  return text;
}

export function pexelsHttpsUrl(
  value: string | undefined,
  kind: 'profile' | 'photo',
): string | null {
  const raw = value?.trim() ?? '';
  if (!raw.startsWith('https://www.pexels.com/')) return null;
  let url: URL;
  try {
    url = new URL(raw);
  } catch {
    return null;
  }
  if (url.protocol !== 'https:' || url.username || url.password) return null;
  if (url.hostname !== 'www.pexels.com') return null;
  if (url.pathname.includes('..') || url.pathname.includes('\\')) return null;
  const photo = url.pathname.startsWith('/photo/');
  if (kind === 'photo' && !photo) return null;
  if (kind === 'profile' && photo) return null;
  return url.toString();
}

export function photoCreditFromFields(input: {
  photographer?: string;
  photographerUrl?: string;
  photoUrl?: string;
}): PhotoCreditModel | null {
  const photographer = cleanName(input.photographer);
  const photographerUrl = pexelsHttpsUrl(input.photographerUrl, 'profile');
  const photoUrl = pexelsHttpsUrl(input.photoUrl, 'photo');
  if (!photographer || !photographerUrl || !photoUrl) return null;
  return { photographer, photographerUrl, photoUrl };
}

const LOCAL_MEDIA =
  /^\/media\/[a-z0-9]+(?:-[a-z0-9]+)*\/[a-z0-9]+(?:-[a-z0-9]+)*\/(?:cover|body-[1-9])\.(?:jpe?g|png|webp)$/;

export function localMediaSrc(src: string | undefined): string | null {
  const raw = src?.trim() ?? '';
  if (!LOCAL_MEDIA.test(raw)) return null;
  return raw;
}
