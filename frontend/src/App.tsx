import type { ReactNode } from 'react';
import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom';
import { USE_MOCK, type Role } from './api';
import { AuthProvider } from './app/auth';
import { useAuth } from './app/authContext';
import { ROLE_HOME } from './app/roles';
import { ToastProvider } from './app/toast';
import { Shell } from './components/Shell';
import { LoginPage } from './pages/LoginPage';
import { DevSignupPage } from './pages/DevSignupPage';
import { HomePage } from './pages/HomePage';
import { AccountPage } from './pages/account/AccountPage';
import { AccountEditPage } from './pages/account/AccountEditPage';
import { ScanImportPage } from './pages/setup/ScanImportPage';
import { PhotoImportPage } from './pages/setup/photo/PhotoImportPage';
import { VideoImportPage } from './pages/setup/video/VideoImportPage';
import { SetupEntry } from './pages/setup/SetupEntry';
import { LayoutEditPage } from './pages/setup/LayoutEditPage';
import { SensorConnectPage } from './pages/setup/SensorConnectPage';
import { PlacementPage } from './pages/setup/PlacementPage';
import { BaselinePage } from './pages/setup/BaselinePage';
import { DetectTestPage } from './pages/setup/DetectTestPage';
import { HqPlaceholderPage } from './pages/hq/HqPlaceholderPage';
import { PeriodSummaryPage } from './pages/hq/report/PeriodSummaryPage';
import { ReportDetailPage } from './pages/hq/report/ReportDetailPage';
import { ReportListPage } from './pages/hq/report/ReportListPage';
import { HqProvider } from './pages/hq/HqState';
import { HqDashboardPage } from './pages/hq/HqPages';
import { HqLivePage } from './pages/hq/HqLivePage';

function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <div className="center-msg">불러오는 중…</div>;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return children;
}

/** 다른 역할의 화면으로 들어오면 내 시작 화면으로 돌려보낸다 */
function RequireRole({ role }: { role: Role }) {
  const { user } = useAuth();
  if (user && user.role !== role) return <Navigate to={ROLE_HOME[user.role]} replace />;
  return <Outlet />;
}

export function App() {
  return (
    <AuthProvider>
      <ToastProvider><HqProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            {/* 개발자용 임시 감독관 가입. 화면 어디에도 링크 없이 주소로만 들어온다 */}
            <Route path="/dev/signup" element={<DevSignupPage />} />
            <Route
              element={
                <RequireAuth>
                  <Shell />
                </RequireAuth>
              }
            >
              {/* 공통 */}
              <Route path="account" element={<AccountPage />} />
              <Route path="account/edit" element={<AccountEditPage />} />

              {/* 감독관 · 고사실 사전 세팅 */}
              <Route element={<RequireRole role="proctor" />}>
                <Route index element={<HomePage />} />
                <Route path="setup" element={<SetupEntry />} />
                {/* 고사실 스캔은 휴대폰 영상 등록이 기본. LiDAR 스캔 파일은 따로, 사진 등록은 버튼만 내렸다 */}
                <Route path="setup/room" element={<VideoImportPage />} />
                <Route path="setup/room/lidar" element={<ScanImportPage />} />
                <Route path="setup/room/photo" element={<PhotoImportPage />} />
                <Route path="setup/room/video" element={<Navigate to="/setup/room" replace />} />
                <Route path="setup/scan" element={<Navigate to="/setup/room" replace />} />
                <Route path="setup/layout" element={<LayoutEditPage />} />
                <Route path="setup/sensors" element={<SensorConnectPage />} />
                <Route path="setup/placement" element={<PlacementPage />} />
                <Route path="setup/baseline" element={<BaselinePage />} />
                <Route path="setup/detect-test" element={<DetectTestPage />} />
              </Route>

              {/* 시험장 본부 · 시험 진행과 리포트 */}
              <Route path="hq" element={<RequireRole role="hq_admin" />}>
                <Route index element={USE_MOCK ? <HqDashboardPage /> : <HqPlaceholderPage title="대시보드" figma="C-01" />} />
                <Route path="live" element={USE_MOCK ? <HqLivePage /> : <HqPlaceholderPage title="실시간 탐지" figma="C-02" />} />
                <Route path="summary/:periodNo" element={<PeriodSummaryPage />} />
                <Route path="reports" element={<ReportListPage />} />
                <Route path="reports/:reportId" element={<ReportDetailPage />} />
              </Route>
            </Route>
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </BrowserRouter>
      </HqProvider></ToastProvider>
    </AuthProvider>
  );
}
