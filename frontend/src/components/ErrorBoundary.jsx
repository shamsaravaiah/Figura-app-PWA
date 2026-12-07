import { Component } from 'react';

export class ErrorBoundary extends Component {
  state = { error: null };
  static getDerivedStateFromError(error) { return { error }; }
  componentDidCatch(error, info) {
    // Hook for Azure Application Insights (window.appInsights) if configured.
    try { window.appInsights?.trackException({ exception: error, properties: { stack: info?.componentStack } }); } catch { /* ignore */ }
    console.error(error);
  }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="empty" style={{ minHeight: '80dvh', justifyContent: 'center' }}>
        <h3>Something went wrong</h3>
        <p>Reload the page to continue. Your saved outfits and likes are safe.</p>
        <button className="btn btn--light" onClick={() => location.reload()}>Reload</button>
      </div>
    );
  }
}
