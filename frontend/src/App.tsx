import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AuthProvider } from './lib/auth'
import { useAuth } from './lib/authContext'
import { I18nProvider } from './lib/i18n'
import { ToastProvider } from './components/ui'
import Layout from './components/Layout'
import Login from './pages/Login'
import Dashboard from './pages/Dashboard'
import Routers from './pages/Routers'
import Sites from './pages/Sites'
import Plans from './pages/Plans'
import Vouchers from './pages/Vouchers'
import Batches from './pages/Batches'
import PrintBatch from './pages/PrintBatch'
import Sessions from './pages/Sessions'
import Sales from './pages/Sales'
import Resellers from './pages/Resellers'
import Payments from './pages/Payments'
import Portal from './pages/Portal'
import Settings from './pages/Settings'
import Users from './pages/Users'
import Integrations from './pages/Integrations'
import MyShop from './pages/MyShop'
import Wan from './pages/Wan'
import Bandwidth from './pages/Bandwidth'
import Backups from './pages/Backups'
import Promos from './pages/Promos'
import Reports from './pages/Reports'

function Protected() {
  const { user, loading } = useAuth()
  if (loading) return <div className="flex h-full items-center justify-center text-slate-400">…</div>
  return user ? <Layout /> : <Navigate to="/login" replace />
}

export default function App() {
  return (
    <I18nProvider>
      <ToastProvider>
        <AuthProvider>
          <BrowserRouter>
            <Routes>
              <Route path="/login" element={<Login />} />
              <Route element={<Protected />}>
                <Route index element={<Dashboard />} />
                <Route path="routers" element={<Routers />} />
                <Route path="sites" element={<Sites />} />
                <Route path="plans" element={<Plans />} />
                <Route path="vouchers" element={<Vouchers />} />
                <Route path="batches" element={<Batches />} />
                <Route path="batches/:id/print" element={<PrintBatch />} />
                <Route path="sessions" element={<Sessions />} />
                <Route path="sales" element={<Sales />} />
                <Route path="resellers" element={<Resellers />} />
                <Route path="shop" element={<MyShop />} />
                <Route path="wan" element={<Wan />} />
                <Route path="bandwidth" element={<Bandwidth />} />
                <Route path="backups" element={<Backups />} />
                <Route path="payments" element={<Payments />} />
                <Route path="promos" element={<Promos />} />
                <Route path="reports" element={<Reports />} />
                <Route path="portal" element={<Portal />} />
                <Route path="settings" element={<Settings />} />
                <Route path="users" element={<Users />} />
                <Route path="integrations" element={<Integrations />} />
              </Route>
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </BrowserRouter>
        </AuthProvider>
      </ToastProvider>
    </I18nProvider>
  )
}
