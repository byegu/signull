// 공통 화면 틀. 화면별 CSS·index.css보다 먼저 로드되어야 화면별 예외가 우선하므로 첫 import로 유지한다.
import './styles/shell.css';
import type { ReactNode } from 'react';
import { createBrowserRouter, createRoutesFromElements, Navigate, Outlet, Route, RouterProvider, useLocation } from 'react-router-dom';
import type { Role } from './api';
import { AuthProvider } from './app/auth';
import { VideoWorkflowProvider } from './app/videoWorkflow';
import { EditProtectionProvider } from './app/editProtection';
import { useAuth } from './app/authContext';
import { ROLE_HOME } from './app/roles';
import { ToastProvider } from './app/toast';
import { Shell } from './components/Shell';
import { JoinPage, WaitingPage } from './pages/OnboardingPages';
import { ProctorManagementPage } from './pages/hq/ProctorManagementPage';
import { LoginPage } from './pages/LoginPage';
import { DevSignupPage } from './pages/DevSignupPage';
import { HomePage } from './pages/HomePage';
import { ProctorLivePage } from './pages/ProctorLivePage';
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
import { PeriodSummaryPage } from './pages/hq/report/PeriodSummaryPage';
import { ReportDetailPage } from './pages/hq/report/ReportDetailPage';
import { ReportListPage } from './pages/hq/report/ReportListPage';
import { HqDashboardPage } from './pages/hq/HqPages';
import { HqLivePage } from './pages/hq/HqLivePage';
import { SERVICE_API, hasServiceToken, isServerProctor } from './api/service';
import { syncServerRoomToMock } from './api/proctorHome';
import { useAsync } from './lib/useAsync';
import { Page } from './components/Shell';
import { AppError } from './components/AppError';
import { HqServerUnavailable } from './pages/hq/HqServerPage';
import { HqViewProvider } from './pages/hq/hqView';
import { ErrorState } from './components/ui';

/**
 * 서버 계정 감독관도 목업 계정과 같은 화면을 쓴다. 서버와 아직 연동되지 않은 세팅 화면(03~05)은 목업 세션으로 동작하므로,
 * 들어가기 전에 서버 배치를 목업에 맞춘다(홈은 스스로 맞춘다)
 */
function ProctorRoute({ children, home = false }: { children: ReactNode; home?: boolean }) {
  const { user } = useAuth();
  return isServerProctor(user) && !home ? <ServerRoomSync>{children}</ServerRoomSync> : children;
}
function ServerRoomSync({ children }: { children: ReactNode }) {
  const sync = useAsync(syncServerRoomToMock);
  if (sync.error) return <Page crumbs={['감독관', '고사실']}><ErrorState message={sync.error} onRetry={sync.reload} /></Page>;
  if (!sync.data) return <Page crumbs={['감독관', '고사실']}><p className="muted">고사실 배치를 맞추는 중…</p></Page>;
  return children;
}

/** 본부 대시보드·실시간 탐지. 자료는 HqViewProvider가 서버에서 채운다 */
function HqRoute({ detail = false }: { detail?: boolean }) {
  return detail ? <HqLivePage /> : <HqDashboardPage />;
}
function ReportRoute({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  return user && SERVICE_API && hasServiceToken() ? <HqServerUnavailable /> : children;
}

export function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <div className="center-msg">불러오는 중…</div>;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  if (user.enrollmentStatus === 'PENDING') return <Navigate to="/waiting" replace />;
  return <VideoWorkflowProvider key={`${user.role}:${user.userId}`}>{children}</VideoWorkflowProvider>;
}

/** 다른 역할의 화면으로 들어오면 내 시작 화면으로 돌려보낸다 */
function RequireRole({ role }: { role: Role }) {
  const { user } = useAuth();
  if (user && user.role !== role) return <Navigate to={ROLE_HOME[user.role]} replace />;
  return <Outlet />;
}

const router = createBrowserRouter(createRoutesFromElements(
  // 화면을 그리다 난 오류(재배포로 사라진 3D 파일 등)는 기본 오류 화면 대신 AppError 가 안내한다
  <Route errorElement={<AppError />}>
    <Route path="/login" element={<LoginPage />} />
    <Route path="/join" element={<JoinPage />} />
    <Route path="/waiting" element={<WaitingPage />} />
    {/* 개발자용 임시 감독관 가입. 화면 어디에도 링크 없이 주소로만 들어온다 */}
    <Route path="/dev/signup" element={<DevSignupPage />} />
    <Route
      element={
        <RequireAuth>
          <HqViewProvider>
            <Shell />
          </HqViewProvider>
        </RequireAuth>
      }
    >
      {/* 공통 */}
      <Route path="account" element={<AccountPage />} />
      <Route path="account/edit" element={<AccountEditPage />} />

      {/* 감독관 · 고사실 사전 세팅 */}
      <Route element={<RequireRole role="proctor" />}>
        <Route index element={<ProctorRoute home><HomePage /></ProctorRoute>} />
        {/* 실시간 탐지: 배정 고사실만 (api/proctorHome proctorLiveRoom) */}
        <Route path="live" element={<ProctorLivePage />} />
        <Route path="setup" element={<ProctorRoute home><SetupEntry /></ProctorRoute>} />
        {/* 고사실 스캔은 휴대폰 영상 등록이 기본. LiDAR 스캔 파일은 따로, 사진 등록은 버튼만 내렸다 */}
        <Route path="setup/room" element={<VideoImportPage />} />
        <Route path="setup/room/lidar" element={<ProctorRoute><ScanImportPage /></ProctorRoute>} />
        <Route path="setup/room/photo" element={<ProctorRoute><PhotoImportPage /></ProctorRoute>} />
        <Route path="setup/room/video" element={<Navigate to="/setup/room" replace />} />
        <Route path="setup/scan" element={<Navigate to="/setup/room" replace />} />
        <Route path="setup/layout" element={<LayoutEditPage />} />
        <Route path="setup/sensors" element={<ProctorRoute><SensorConnectPage /></ProctorRoute>} />
        <Route path="setup/placement" element={<ProctorRoute><PlacementPage /></ProctorRoute>} />
        <Route path="setup/baseline" element={<ProctorRoute><BaselinePage /></ProctorRoute>} />
        <Route path="setup/detect-test" element={<ProctorRoute><DetectTestPage /></ProctorRoute>} />
      </Route>

      {/* 시험장 본부 · 시험 진행과 리포트 */}
      <Route path="hq" element={<RequireRole role="hq_admin" />}>
        <Route index element={<HqRoute />} />
        <Route path="proctors" element={<ProctorManagementPage />} />
        <Route path="live" element={<HqRoute detail />} />
        <Route path="summary/:periodNo" element={<ReportRoute><PeriodSummaryPage /></ReportRoute>} />
        <Route path="reports" element={<ReportRoute><ReportListPage /></ReportRoute>} />
        <Route path="reports/:reportId" element={<ReportRoute><ReportDetailPage /></ReportRoute>} />
      </Route>
    </Route>
    <Route path="*" element={<Navigate to="/" replace />} />
  </Route>,
));

export function App() {
  return (
    <AuthProvider>
      <ToastProvider>
        <EditProtectionProvider>
          <RouterProvider router={router} />
        </EditProtectionProvider>
      </ToastProvider>
    </AuthProvider>
  );
}
