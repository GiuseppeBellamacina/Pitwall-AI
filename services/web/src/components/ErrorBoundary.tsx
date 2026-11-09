// Catches render errors of a subtree and shows a fallback with a reset.

import { Component, type ReactNode } from "react";

type BoundaryProps = { fallback: (error: Error, reset: () => void) => ReactNode; children: ReactNode };

/** Shows `fallback` instead of a blank page when its subtree throws while rendering. */
export class ErrorBoundary extends Component<BoundaryProps, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error) {
    console.error("PitWall UI error:", error);
  }

  render() {
    const { error } = this.state;
    return error ? this.props.fallback(error, () => this.setState({ error: null })) : this.props.children;
  }
}
