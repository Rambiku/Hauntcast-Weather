/** Base speed ("1.0x") of the foreground layer, in CSS pixels per second. Scrolls to the left. */
export const BASE_SPEED_PX_PER_S = 24
/** The far layer moves slower than the foreground to give depth. */
export const FAR_SPEED_FACTOR = 0.4

export const IMAGE_ASPECT = 1600 / 900
/** The foreground strip is the bottom of the picture (sidewalk and street): y >= 745 of 900. */
export const NEAR_STRIP_RATIO = (900 - 745) / 900

export interface Timing {
  tileHeight: number
  farDuration: number
  nearDuration: number
}

/**
 * Tiles are mirrored ([A][A flipped][A][A flipped]) so seams are invisible and
 * one loop moves a pair. Duration = pair width / speed.
 */
export function computeTiming(viewportWidth: number, viewportHeight: number): Timing {
  // The picture must cover the viewport: at least as tall as it, and wide enough.
  const tileHeight = Math.max(viewportHeight, viewportWidth / IMAGE_ASPECT)
  const pairWidth = tileHeight * IMAGE_ASPECT * 2
  return {
    tileHeight,
    farDuration: pairWidth / (BASE_SPEED_PX_PER_S * FAR_SPEED_FACTOR),
    nearDuration: pairWidth / BASE_SPEED_PX_PER_S,
  }
}
