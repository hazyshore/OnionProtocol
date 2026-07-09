export type PricePoint = {
  time: string
  price: number
  timestamp: number
}

export type KLinePoint = {
  time: string
  open: number
  high: number
  low: number
  close: number
  timestamp: number
}

// The behavior-equivalent renderer is still in index.ts for the first
// source-restoration pass. This file anchors the intended module boundary.
