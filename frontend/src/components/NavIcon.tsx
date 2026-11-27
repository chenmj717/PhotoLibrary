interface NavIconProps {
  view: string
}

const iconProps = {
  width: 18,
  height: 18,
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.7,
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
  className: 'nav-icon',
  'aria-hidden': true,
}

export function NavIcon({ view }: NavIconProps) {
  switch (view) {
    case 'library':
      return (
        <svg {...iconProps}>
          <rect x="3" y="4.5" width="18" height="15" rx="2.5" />
          <circle cx="8.5" cy="10" r="1.6" />
          <path d="m21 15.5-4.5-4.5L9 19.5" />
        </svg>
      )
    case 'timeline':
      return (
        <svg {...iconProps}>
          <circle cx="12" cy="12" r="8.5" />
          <path d="M12 7.5V12l3 2" />
        </svg>
      )
    case 'map':
      return (
        <svg {...iconProps}>
          <path d="M12 21s6.5-5.4 6.5-11a6.5 6.5 0 1 0-13 0C5.5 15.6 12 21 12 21Z" />
          <circle cx="12" cy="10" r="2.4" />
        </svg>
      )
    case 'trips':
      return (
        <svg {...iconProps}>
          <rect x="3.5" y="7" width="17" height="13" rx="2.5" />
          <path d="M9 7V5.5A1.5 1.5 0 0 1 10.5 4h3A1.5 1.5 0 0 1 15 5.5V7" />
          <path d="M3.5 12h17" />
        </svg>
      )
    case 'albums':
      return (
        <svg {...iconProps}>
          <rect x="3" y="4" width="18" height="16" rx="2.5" />
          <path d="M3 15l4.5-4.5L13 16M14 13l2.5-2.5L21 15" />
        </svg>
      )
    case 'tags':
      return (
        <svg {...iconProps}>
          <path d="M20.6 13.4l-7.2 7.2a2 2 0 0 1-2.8 0L3.5 13.5V4.5h9l8.1 8.1a1.2 1.2 0 0 1 0 .8Z" />
          <circle cx="8" cy="9" r="1.4" />
        </svg>
      )
    case 'search':
      return (
        <svg {...iconProps}>
          <circle cx="10.8" cy="10.8" r="6.8" />
          <path d="m20 20-4.2-4.2" />
        </svg>
      )
    case 'duplicates':
      return (
        <svg {...iconProps}>
          <rect x="8" y="8" width="12" height="12" rx="2" />
          <path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2" />
        </svg>
      )
    case 'favorites':
      return (
        <svg {...iconProps}>
          <path d="M12 20.5s-7.5-4.6-7.5-10a3.8 3.8 0 0 1 7.5-1.3A3.8 3.8 0 0 1 19.5 10.5c0 5.4-7.5 10-7.5 10Z" />
        </svg>
      )
    default:
      return (
        <svg {...iconProps}>
          <circle cx="12" cy="12" r="3.2" />
          <path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06A1.7 1.7 0 0 0 15 19.4a1.7 1.7 0 0 0-1 .6 1.7 1.7 0 0 0-.36 1V21a2 2 0 1 1-4 0v-.09A1.7 1.7 0 0 0 8.6 19.4a1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.7 1.7 0 0 0 4.6 15a1.7 1.7 0 0 0-.6-1 1.7 1.7 0 0 0-1-.36H3a2 2 0 1 1 0-4h.09A1.7 1.7 0 0 0 4.6 8.6a1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.7 1.7 0 0 0 9 4.6a1.7 1.7 0 0 0 1-.6 1.7 1.7 0 0 0 .36-1V3a2 2 0 1 1 4 0v.09A1.7 1.7 0 0 0 15.4 4.6a1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.7 1.7 0 0 0 19.4 9c.14.36.36.7.6 1 .27.28.62.42 1 .36h.1a2 2 0 1 1 0 4h-.09a1.7 1.7 0 0 0-1.6 1Z" />
        </svg>
      )
  }
}