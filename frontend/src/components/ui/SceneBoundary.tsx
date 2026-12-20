import { Component, type ErrorInfo, type ReactNode } from 'react'

interface Props {
  readonly fallback: ReactNode
  readonly children: ReactNode
  /** Optional notification when the 3D layer fails. */
  readonly onError?: () => void
}

interface State {
  readonly failed: boolean
}

/**
 * Catches failures from the 3D layer (e.g. a WebGL context that cannot be
 * created, or a lost GPU) and shows the fallback instead of a blank page.
 */
export class SceneBoundary extends Component<Props, State> {
  state: State = { failed: false }

  static getDerivedStateFromError(): State {
    return { failed: true }
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('3D venue failed to render', error, info.componentStack)
    this.props.onError?.()
  }

  render(): ReactNode {
    return this.state.failed ? this.props.fallback : this.props.children
  }
}
