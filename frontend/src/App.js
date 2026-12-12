import React, { useState, useMemo } from 'react';
import axios from 'axios';
import {
  AreaChart, Area, XAxis, YAxis, CartesianGrid,
  Tooltip, ResponsiveContainer, ReferenceLine
} from 'recharts';
import {
  Search, ExternalLink, AlertCircle, Star, X, Store, SlidersHorizontal
} from 'lucide-react';
import './App.css';

const API_URL = process.env.REACT_APP_API_URL || 'http://127.0.0.1:8000';

const formatINR = (val) =>
  `₹${Number(val || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;

const App = () => {
  const [productQuery, setProductQuery] = useState('Logitech M185');
  const [unitCost, setUnitCost] = useState('');
  const [result, setResult] = useState(null);
  const [selectedComp, setSelectedComp] = useState(null);
  const [chartMode, setChartMode] = useState('profit'); // 'profit' | 'revenue'
  const [sortBy, setSortBy] = useState('price_asc'); // 'price_asc' | 'price_desc' | 'rating'
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const handleAnalyze = async (e) => {
    e.preventDefault();
    setError('');

    if (!productQuery.trim()) {
      setError('Enter a product name to search.');
      return;
    }

    const payload = { product_query: productQuery.trim() };
    if (unitCost !== '' && Number(unitCost) > 0) {
      payload.unit_cost = Number(unitCost);
    }

    setLoading(true);
    try {
      const { data } = await axios.post(`${API_URL}/analyze`, payload);
      setResult(data);
      setSelectedComp(data.competitors?.[0] || null);
    } catch (err) {
      const msg = err.response?.data?.detail || `Could not reach backend at ${API_URL}`;
      setError(typeof msg === 'string' ? msg : JSON.stringify(msg));
    } finally {
      setLoading(false);
    }
  };

  const sortedCompetitors = useMemo(() => {
    if (!result?.competitors) return [];
    const list = [...result.competitors];
    if (sortBy === 'price_asc') list.sort((a, b) => a.price - b.price);
    if (sortBy === 'price_desc') list.sort((a, b) => b.price - a.price);
    if (sortBy === 'rating') list.sort((a, b) => (b.rating || 0) - (a.rating || 0));
    return list;
  }, [result, sortBy]);

  const fallbackThumb =
    result?.competitors?.find((c) => c.thumbnail)?.thumbnail || '';

  const getPriceDelta = (compPrice) => {
    if (!result?.recommended_price) return null;
    const diff = compPrice - result.recommended_price;
    if (Math.abs(diff) < 1) return { label: 'Matches optimal', tone: 'neutral' };
    if (diff > 0) return { label: `+${formatINR(diff)} vs optimal`, tone: 'above' };
    return { label: `-${formatINR(Math.abs(diff))} vs optimal`, tone: 'below' };
  };

  return (
    <div className="workspace">
      {/* Slim Top Navigation & Search Bar */}
      <header className="topbar">
        <div className="brand">
          <span className="brand-name">PriceOptix</span>
          <span className="brand-region">IN</span>
        </div>

        <form className="search-bar" onSubmit={handleAnalyze}>
          <div className="search-input-wrap">
            <Search size={16} className="search-icon" />
            <input
              type="text"
              value={productQuery}
              onChange={(e) => setProductQuery(e.target.value)}
              placeholder="Search products (e.g. Logitech M185, iPhone 16 256GB)"
            />
          </div>

          <div className="cost-input-wrap" title="Optional: Your unit cost in INR">
            <span className="cost-prefix">Cost ₹</span>
            <input
              type="number"
              min="1"
              step="any"
              value={unitCost}
              onChange={(e) => setUnitCost(e.target.value)}
              placeholder="Auto"
            />
          </div>

          <button type="submit" className="btn-analyze" disabled={loading}>
            {loading ? 'Analyzing...' : 'Analyze'}
          </button>
        </form>

        <div className="topbar-meta">
          <span className={`status-dot ${loading ? 'busy' : ''}`} />
          <span>{result ? result.data_source : 'Ready'}</span>
        </div>
      </header>

      {error && (
        <div className="error-strip">
          <AlertCircle size={15} />
          <span>{error}</span>
          <button type="button" className="icon-btn" onClick={() => setError('')}>
            <X size={14} />
          </button>
        </div>
      )}

      {/* Docked Two-Pane Body */}
      <main className="docked-body">
        {/* LEFT DOCKED PANE: Pricing & Analytics */}
        <aside className="left-dock">
          {!result ? (
            <div className="dock-empty">
              <p className="dock-empty-title">No product analyzed yet</p>
              <p className="dock-empty-sub">
                Search any product above to fetch live Indian store listings and calculate your optimal sell price.
              </p>
            </div>
          ) : (
            <div className="dock-content">
              {/* Primary Optimal Price Card */}
              <section className="panel hero-panel">
                <div className="hero-top">
                  <span className="label">Optimal Sell Price</span>
                  {result.recommended_price <= 1000 && (
                    <span className="pill-green">0% Referral Tier</span>
                  )}
                </div>
                <div className="hero-price">{formatINR(result.recommended_price)}</div>
                <div className="benchmark-row">
                  <span>
                    Anchor:{' '}
                    <strong>
                      {formatINR(
                        result.market_benchmarks?.market_anchor ??
                          result.market_benchmarks?.avg_price
                      )}
                    </strong>
                  </span>
                  <span>
                    Range: {formatINR(result.market_benchmarks?.min_price)} –{' '}
                    {formatINR(result.market_benchmarks?.max_price)}
                  </span>
                </div>
              </section>

              {/* Compact 2x2 KPI Grid */}
              <section className="kpi-grid">
                <div className="kpi-box">
                  <span className="label">Expected Profit</span>
                  <span className="kpi-num green">{formatINR(result.expected_profit)}</span>
                  <span className="kpi-meta">Est. {result.expected_qty} units</span>
                </div>
                <div className="kpi-box">
                  <span className="label">Net Margin</span>
                  <span className={`kpi-num ${result.margin_achievable ? '' : 'red'}`}>
                    {result.net_margin_pct}%
                  </span>
                  <span className="kpi-meta">
                    {result.is_cost_estimated ? 'Est. cost' : 'Your cost'}:{' '}
                    {formatINR(result.estimated_unit_cost)}
                  </span>
                </div>
                <div className="kpi-box">
                  <span className="label">Expected Revenue</span>
                  <span className="kpi-num">{formatINR(result.expected_revenue)}</span>
                  <span className="kpi-meta">
                    Max rev @ {formatINR(result.revenue_maximizing_price)}
                  </span>
                </div>
                <div className="kpi-box">
                  <span className="label">Total Fees / Unit</span>
                  <span className="kpi-num">
                    {formatINR(result.fee_breakdown?.total_fee_per_unit)}
                  </span>
                  <span className="kpi-meta">Incl. 18% GST</span>
                </div>
              </section>

              {/* Plain Pricing Note */}
              <section className="panel note-panel">
                <span className="label">Pricing Summary</span>
                <p className="note-text">{result.strategy_insight}</p>
              </section>

              {/* Fee Breakdown Table */}
              {result.fee_breakdown && (
                <section className="panel">
                  <span className="label">Marketplace Fee Breakdown (Per Unit)</span>
                  <div className="fee-list">
                    <div className="fee-row">
                      <span>Referral Fee</span>
                      <span>{formatINR(result.fee_breakdown.referral_fee)}</span>
                    </div>
                    <div className="fee-row">
                      <span>Closing Fee</span>
                      <span>{formatINR(result.fee_breakdown.closing_fee)}</span>
                    </div>
                    <div className="fee-row">
                      <span>Shipping / Logistics</span>
                      <span>{formatINR(result.fee_breakdown.shipping_fee)}</span>
                    </div>
                    <div className="fee-row">
                      <span>GST on Fees (18%)</span>
                      <span>{formatINR(result.fee_breakdown.gst_on_fees)}</span>
                    </div>
                    <div className="fee-row total">
                      <span>Total Deductions</span>
                      <span>{formatINR(result.fee_breakdown.total_fee_per_unit)}</span>
                    </div>
                  </div>
                </section>
              )}

              {/* Elasticity Curve */}
              <section className="panel">
                <div className="panel-header">
                  <span className="label">
                    {chartMode === 'profit' ? 'Profit Curve' : 'Revenue Curve'}
                  </span>
                  <div className="segmented">
                    <button
                      type="button"
                      className={chartMode === 'profit' ? 'active' : ''}
                      onClick={() => setChartMode('profit')}
                    >
                      Profit
                    </button>
                    <button
                      type="button"
                      className={chartMode === 'revenue' ? 'active' : ''}
                      onClick={() => setChartMode('revenue')}
                    >
                      Revenue
                    </button>
                  </div>
                </div>

                <div style={{ width: '100%', height: 190 }}>
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart
                      data={result.chart_data}
                      margin={{ top: 10, right: 8, left: -12, bottom: 0 }}
                    >
                      <defs>
                        <linearGradient id="curveGrad" x1="0" y1="0" x2="0" y2="1">
                          <stop
                            offset="5%"
                            stopColor={chartMode === 'profit' ? '#137333' : '#1a73e8'}
                            stopOpacity={0.2}
                          />
                          <stop
                            offset="95%"
                            stopColor={chartMode === 'profit' ? '#137333' : '#1a73e8'}
                            stopOpacity={0}
                          />
                        </linearGradient>
                      </defs>
                      <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e8eaed" />
                      <XAxis
                        dataKey="price"
                        tickFormatter={(v) => `₹${v}`}
                        fontSize={11}
                        stroke="#5f6368"
                        tickLine={false}
                      />
                      <YAxis
                        tickFormatter={(v) => `₹${v}`}
                        fontSize={11}
                        stroke="#5f6368"
                        tickLine={false}
                      />
                      <Tooltip
                        formatter={(val) => [
                          formatINR(val),
                          chartMode === 'profit' ? 'Net Profit' : 'Revenue',
                        ]}
                        labelFormatter={(label) => `Price: ${formatINR(label)}`}
                        contentStyle={{
                          borderRadius: 8,
                          border: '1px solid #dadce0',
                          fontSize: 12,
                        }}
                      />
                      <ReferenceLine
                        x={result.recommended_price}
                        stroke="#202124"
                        strokeDasharray="3 3"
                      />
                      <Area
                        type="monotone"
                        dataKey={chartMode}
                        stroke={chartMode === 'profit' ? '#137333' : '#1a73e8'}
                        strokeWidth={2}
                        fill="url(#curveGrad)"
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              </section>
            </div>
          )}
        </aside>

        {/* RIGHT DOCKED PANE: Google Shopping–Style Listings & Preview */}
        <section className="right-dock">
          {!result ? (
            <div className="right-empty">
              <Store size={28} strokeWidth={1.5} />
              <p>Competitor listings and store previews will appear here.</p>
            </div>
          ) : (
            <>
              {/* Toolbar */}
              <div className="listings-toolbar">
                <div className="toolbar-left">
                  <h2 className="results-heading">
                    {result.competitors.length} verified listings for “{result.product_query}”
                  </h2>
                  <span className="filter-summary">
                    {result.cleaning_stats.total_fetched} fetched ·{' '}
                    {result.cleaning_stats.rejected_mismatch} mismatches &{' '}
                    {result.cleaning_stats.rejected_outliers} outliers removed
                  </span>
                </div>

                <div className="toolbar-right">
                  <SlidersHorizontal size={14} />
                  <select value={sortBy} onChange={(e) => setSortBy(e.target.value)}>
                    <option value="price_asc">Price: Low to High</option>
                    <option value="price_desc">Price: High to Low</option>
                    <option value="rating">Highest Rated</option>
                  </select>
                </div>
              </div>

              {/* Docked Listing Preview Card */}
              {selectedComp && (
                <div className="preview-drawer">
                  <div className="preview-thumb">
                    {selectedComp.thumbnail || fallbackThumb ? (
                      <img
                        src={selectedComp.thumbnail || fallbackThumb}
                        alt={selectedComp.title}
                      />
                    ) : (
                      <div className="thumb-placeholder">
                        <Store size={24} strokeWidth={1.5} />
                        <span>{selectedComp.source}</span>
                      </div>
                    )}
                  </div>

                  <div className="preview-info">
                    <div className="preview-meta">
                      <span className="store-tag">{selectedComp.source}</span>
                      {selectedComp.rating && (
                        <span className="rating-tag">
                          <Star size={12} fill="#fbbc04" color="#fbbc04" />
                          {selectedComp.rating}
                        </span>
                      )}
                      {selectedComp.match_score && (
                        <span className="match-tag">{selectedComp.match_score}% match</span>
                      )}
                    </div>

                    <h3 className="preview-title">{selectedComp.title}</h3>

                    <div className="preview-price-row">
                      <span className="preview-price">{formatINR(selectedComp.price)}</span>
                      {(() => {
                        const delta = getPriceDelta(selectedComp.price);
                        return delta ? (
                          <span className={`delta-chip ${delta.tone}`}>{delta.label}</span>
                        ) : null;
                      })()}
                    </div>
                  </div>

                  <div className="preview-actions">
                    {selectedComp.link ? (
                      <a
                        className="btn-store"
                        href={selectedComp.link}
                        target="_blank"
                        rel="noreferrer"
                      >
                        Open on {selectedComp.source}
                        <ExternalLink size={14} />
                      </a>
                    ) : (
                      <span className="no-link">No direct link</span>
                    )}
                  </div>
                </div>
              )}

              {/* Google Shopping–Style Product Grid */}
              <div className="shopping-grid">
                {sortedCompetitors.map((comp, idx) => {
                  const isSelected =
                    selectedComp &&
                    selectedComp.title === comp.title &&
                    selectedComp.source === comp.source &&
                    selectedComp.price === comp.price;
                  const delta = getPriceDelta(comp.price);

                  return (
                    <article
                      key={`${comp.source}-${idx}`}
                      className={`product-card ${isSelected ? 'selected' : ''}`}
                      onClick={() => setSelectedComp(comp)}
                    >
                      <div className="card-media">
                        {comp.thumbnail || fallbackThumb ? (
                          <img
                            src={comp.thumbnail || fallbackThumb}
                            alt={comp.title}
                            loading="lazy"
                          />
                        ) : (
                          <div className="card-media-fallback">
                            <Store size={22} strokeWidth={1.5} />
                            <span>{comp.source}</span>
                          </div>
                        )}
                      </div>

                      <div className="card-body">
                        <h4 className="card-title" title={comp.title}>
                          {comp.title}
                        </h4>

                        <div className="card-price-row">
                          <span className="card-price">{formatINR(comp.price)}</span>
                          {comp.rating && (
                            <span className="card-rating">
                              <Star size={11} fill="#fbbc04" color="#fbbc04" />
                              {comp.rating}
                            </span>
                          )}
                        </div>

                        <div className="card-footer">
                          <span className="card-store">{comp.source}</span>
                          {delta && <span className={`delta-text ${delta.tone}`}>{delta.label}</span>}
                        </div>
                      </div>
                    </article>
                  );
                })}
              </div>
            </>
          )}
        </section>
      </main>
    </div>
  );
};

export default App;