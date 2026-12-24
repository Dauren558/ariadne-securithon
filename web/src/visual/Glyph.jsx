import React from 'react'

// A 20-unit drawing grid with optical overshoot for curves and diagonals.
// Keep the interior open so strokes stay separate on the 15px toolbar.
const shapes = {
  bank: <>
    <path d="M2 7V5.9L10 2l8 3.9V7H2ZM5 10v4.5M10 10v4.5M15 10v4.5M2 17.5h16"/>
  </>,
  analysis: <>
    <path d="M2.5 3v14h15M5.8 12l3.7-4.3 3.1 2.4 4.9-6.4"/>
    <circle cx="9.5" cy="7.7" r="1.5" fill="currentColor" stroke="none"/>
  </>,
  cases: <>
    <path d="M2 15.8V5c0-1 .7-1.6 1.6-1.6h4l2 2h6.8c1 0 1.6.6 1.6 1.6v8.4c0 1-.6 1.6-1.6 1.6H3.6C2.7 17 2 16.5 2 15.8Z"/>
    <path d="M2.4 8.2h15.2m-5.9 5.1h3.1"/>
  </>,
  overview: <>
    <rect x="2.5" y="2.5" width="6.2" height="8" rx="1.2"/>
    <rect x="11.8" y="2.5" width="5.7" height="4.5" rx="1.2"/>
    <rect x="2.5" y="13.5" width="6.2" height="4" rx="1.2"/>
    <rect x="11.8" y="10" width="5.7" height="7.5" rx="1.2"/>
  </>,
  lab: <>
    <path d="M6.4 2.3h7.2M8 2.7v5l-5.1 8a1.25 1.25 0 0 0 1.1 2h12a1.25 1.25 0 0 0 1.1-2l-5.1-8v-5M6.8 10.9c2.8-.9 4.4 1.6 7 .7"/>
  </>,
  chat: <>
    <path d="M3.8 3h12.4c1 0 1.8.8 1.8 1.8v8.4c0 1-.8 1.8-1.8 1.8H9l-4.6 3v-3h-.6C2.8 15 2 14.2 2 13.2V4.8C2 3.8 2.8 3 3.8 3Z"/>
    <path d="M5.5 7.3H14M5.5 10.7h5"/>
  </>,
  operations: <>
    <rect x="1.8" y="7.8" width="4.4" height="4.4" rx="1"/>
    <rect x="13.8" y="2.4" width="4.4" height="4.4" rx="1"/>
    <rect x="13.8" y="13.2" width="4.4" height="4.4" rx="1"/>
    <path d="M6.2 10h2.1c1.1 0 1.7-.6 1.7-1.7v-2c0-1.1.6-1.7 1.7-1.7h2M8.3 10c1.1 0 1.7.6 1.7 1.7v2c0 1.1.6 1.7 1.7 1.7h2"/>
  </>,
  revision: <>
    <path d="M2.6 7a7.7 7.7 0 1 1 .1 6.2m-.1-10v4.1h4.1"/>
    <path d="m7 10.7 2.3 2.2 4.4-5"/>
  </>,
  history: <>
    <path d="M2.5 7.3a7.6 7.6 0 1 1 0 5.4m0-9.2v4h3.9M10 5.7v4.6l3.3 2"/>
  </>,
  plus: <path d="M3 10h14M10 3v14"/>,
  arrow: <path d="M2.5 10h14.6m-6-6.1 6.2 6.1-6.2 6.1"/>,
  send: <path d="m2 8.8 16-6.6-6.6 16-2.3-7.1L2 8.8Zm7.1 2.3 8.4-8.4"/>,
  close: <path d="m4.1 4.1 11.8 11.8m0-11.8L4.1 15.9"/>,
  paper: <>
    <path d="M4 3.3C4 2.5 4.5 2 5.3 2h6.1L16 6.6v10.1c0 .8-.5 1.3-1.3 1.3H5.3C4.5 18 4 17.5 4 16.7V3.3Z"/>
    <path d="M11 2.6v4.5h4.5M7 10.6h6M7 14h4.3"/>
  </>,
  settings: <>
    <path d="M2 5.7h3.6m4.4 0h8M2 14.3h8m4.4 0H18"/>
    <circle cx="7.8" cy="5.7" r="2.2"/><circle cx="12.2" cy="14.3" r="2.2"/>
  </>,
  steps: <>
    <circle cx="4.5" cy="4.3" r="1.7"/><circle cx="4.5" cy="15.7" r="1.7"/>
    <path d="M4.5 6v8m5-9.7h8m-8 5.7h5m-5 5.7h8"/>
  </>,
  menu: <path d="M2.5 4.8h15M2.5 10h15M2.5 15.2h15"/>,
  search: <>
    <circle cx="8.7" cy="8.7" r="6.2"/>
    <path d="m13.3 13.3 4.5 4.5"/>
  </>
}

export default function Glyph({name,size=17,...props}) {
  return <svg width={size} height={size} viewBox="0 0 20 20" fill="none" stroke="currentColor"
    strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" focusable="false"
    aria-hidden={props['aria-label'] ? undefined : true} {...props}>
    {Object.hasOwn(shapes,name) ? shapes[name] : null}
  </svg>
}
