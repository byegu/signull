/** 안경 + 신호 로고. 정식 로고 파일이 나오면 교체 */
export function Logo({ size = 1 }: { size?: number }) {
  return (
    <div className="logo" style={{ width: 76 * size }} aria-label="Signull">
      <svg viewBox="0 0 76 44" width={76 * size} height={44 * size}>
        <g fill="none" stroke="#161b2e" strokeWidth="3">
          <rect x="5" y="4" width="26" height="15" rx="7" />
          <rect x="45" y="4" width="26" height="15" rx="7" />
          <path d="M31 9c3-3 11-3 14 0" />
        </g>
        <g fill="#e5484d">
          <circle cx="12" cy="15" r="1.6" />
        </g>
        <g fill="none" stroke="#e5484d" strokeWidth="1.6" strokeLinecap="round">
          <path d="M12 11a4 4 0 0 1 4 4" />
          <path d="M12 7.5a7.5 7.5 0 0 1 7.5 7.5" />
        </g>
        <circle cx="58" cy="11.5" r="2.4" fill="#e5484d" />
        <text x="38" y="40" textAnchor="middle" fontSize="16" fontWeight="800" fill="#161b2e" fontFamily="inherit">
          Signull
        </text>
      </svg>
    </div>
  );
}
