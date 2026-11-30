/**
 * Shared frontend helpers for TokoPintar (XSS protection, formatting, auth sync, logout popup).
 */
window.TokoPintar = (function () {
    function escapeHtml(value) {
        if (value === null || value === undefined) return '';
        return String(value)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function formatRupiah(num) {
        return new Intl.NumberFormat('id-ID', {
            style: 'currency',
            currency: 'IDR',
            minimumFractionDigits: 0
        }).format(num || 0);
    }

    function showGlobalPopup(message, isSuccess = true) {
        let popup = document.getElementById('tp-global-popup');
        if (!popup) {
            popup = document.createElement('div');
            popup.id = 'tp-global-popup';
            popup.style.cssText = [
                'position:fixed',
                'bottom:24px',
                'right:24px',
                'z-index:99999',
                'padding:14px 20px',
                'border-radius:10px',
                'color:#fff',
                'font-weight:700',
                'font-size:0.9rem',
                'box-shadow:0 10px 25px rgba(0,0,0,0.2)',
                'display:flex',
                'align-items:center',
                'gap:10px',
                'transition:opacity 0.25s ease'
            ].join(';');
            document.body.appendChild(popup);
        }
        popup.style.backgroundColor = isSuccess ? '#03AC0E' : '#DC2626';
        const iconClass = isSuccess ? 'bi-check-circle-fill' : 'bi-exclamation-circle-fill';
        popup.innerHTML = `<i class="bi ${iconClass} fs-5"></i><span>${escapeHtml(message)}</span>`;
        popup.style.opacity = '1';
    }

    async function exchangeOAuthSession() {
        const params = new URLSearchParams(window.location.search);
        if (params.get('oauth') !== 'success') return null;

        try {
            const res = await fetch('/api/auth/session-token', {
                method: 'POST',
                credentials: 'same-origin'
            });
            if (!res.ok) return null;
            const data = await res.json();
            if (data.access_token && data.user) {
                const effectiveRole = data.user.active_role || data.user.role || 'pembeli';
                localStorage.setItem('token', data.access_token);
                localStorage.setItem('user_id', data.user.id);
                localStorage.setItem('user_name', data.user.name);
                localStorage.setItem('user_email', data.user.email || '');
                localStorage.setItem('user_role', effectiveRole);
                localStorage.setItem('account_role', data.user.role || 'pembeli');
            }
            params.delete('oauth');
            const cleanQuery = params.toString();
            window.history.replaceState(
                {},
                document.title,
                window.location.pathname + (cleanQuery ? `?${cleanQuery}` : '')
            );
            return data.user || null;
        } catch (err) {
            return null;
        }
    }

    async function syncServerCartAndWishlist() {
        const token = localStorage.getItem('token');
        if (!token) return;

        const headers = {
            'Authorization': `Bearer ${token}`,
            'Content-Type': 'application/json'
        };

        try {
            const localCart = JSON.parse(localStorage.getItem('cart')) || [];
            const cartRes = await fetch('/api/cart/sync', {
                method: 'POST',
                headers,
                body: JSON.stringify({ items: localCart })
            });
            if (cartRes.ok) {
                const cartData = await cartRes.json();
                if (Array.isArray(cartData.data)) {
                    localStorage.setItem('cart', JSON.stringify(cartData.data));
                }
            }
        } catch (e) {}

        try {
            const localWish = JSON.parse(localStorage.getItem('wishlist')) || [];
            const wishRes = await fetch('/api/wishlist/sync', {
                method: 'POST',
                headers,
                body: JSON.stringify({ items: localWish })
            });
            if (wishRes.ok) {
                const wishData = await wishRes.json();
                if (Array.isArray(wishData.data)) {
                    localStorage.setItem('wishlist', JSON.stringify(wishData.data));
                }
            }
        } catch (e) {}
    }

    function trackInteraction(productId, type) {
        const token = localStorage.getItem('token');
        const headers = { 'Content-Type': 'application/json' };
        if (token) headers['Authorization'] = `Bearer ${token}`;

        return fetch('/api/interactions', {
            method: 'POST',
            headers,
            keepalive: true,
            body: JSON.stringify({ product_id: String(productId), type })
        }).catch(() => {});
    }

    async function logout(redirectUrl = '/api/products/view') {
        localStorage.removeItem('token');
        localStorage.removeItem('user_id');
        localStorage.removeItem('user_name');
        localStorage.removeItem('user_email');
        localStorage.removeItem('user_role');
        localStorage.removeItem('account_role');
        localStorage.removeItem('user_phone');

        try {
            await fetch('/api/auth/logout', {
                method: 'POST',
                headers: { 'Accept': 'application/json' },
                credentials: 'same-origin'
            });
        } catch (e) {}

        showGlobalPopup('Anda berhasil keluar (Logout). Mengalihkan halaman...', true);
        setTimeout(() => {
            window.location.href = redirectUrl;
        }, 1200);
    }

    return {
        escapeHtml,
        formatRupiah,
        showGlobalPopup,
        exchangeOAuthSession,
        syncServerCartAndWishlist,
        trackInteraction,
        logout
    };
})();