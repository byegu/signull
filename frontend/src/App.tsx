import type { ReactNode } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { AuthProvider } from './app/auth';
import { useAuth } from './app/authContext';
import { Shell } from './components/Shell';
import { LoginPage } from './pages/LoginPage';
import { HomePage } from './pages/HomePage';
import { AccountPage } from './pages/account/AccountPage';
import { AccountEditPage } from './pages/account/AccountEditPage';
import { ScanImportPage } from './pages/setup/ScanImportPage';
import { SetupEntry } from './pages/setup/SetupEntry';
import { LayoutEditPage } from './pages/setup/LayoutEditPage';
import { SensorConnectPage } from './pages/setup/SensorConnectPage';
import { PlacementPage } from './pages/setup/PlacementPage';
import { BaselinePage } from './pages/setup/BaselinePage';

function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <div className="center-msg">불러오는 중…</div>;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return children;
}

export function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route
            element={
              <RequireAuth>
                <Shell />
              </RequireAuth>
            }
          >
            <Route index element={<HomePage />} />
            <Route path="account" element={<AccountPage />} />
            <Route path="account/edit" element={<AccountEditPage />} />
            <Route path="setup" element={<SetupEntry />} />
            <Route path="setup/room" element={<ScanImportPage />} />
            <Route path="setup/scan" element={<Navigate to="/setup/room" replace />} />
            <Route path="setup/layout" element={<LayoutEditPage />} />
            <Route path="setup/sensors" element={<SensorConnectPage />} />
            <Route path="setup/placement" element={<PlacementPage />} />
            <Route path="setup/baseline" element={<BaselinePage />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
}
