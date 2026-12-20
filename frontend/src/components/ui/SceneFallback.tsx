interface SceneFallbackProps {
  readonly variant: 'loading' | 'unavailable'
}

/** Shown while the 3D bundle loads, or instead of it when WebGL is unavailable. */
export function SceneFallback({ variant }: SceneFallbackProps) {
  return (
    <div className={`scene-fallback scene-fallback--${variant}`}>
      {variant === 'loading' ? (
        <p className="scene-fallback__text" role="status">
          Preparing the venue…
        </p>
      ) : (
        <p className="scene-fallback__text">
          The 3D venue needs WebGL, which this browser or device has turned off.
          The tables and guests are still available through the controls on this page.
        </p>
      )}
    </div>
  )
}
