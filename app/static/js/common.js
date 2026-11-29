/**
 * Shared frontend helpers for TokoPintar (XSS protection, formatting, auth sync).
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
                localStorage.setItem('token', data.access_token);
                localStorage.setItem('user_id', data.user.id);
                localStorage.setItem('user_name', data.user.name);
                localStorage.setItem('user_email', data.user.email || '');
                localStorage.setItem('user_role', data.user.role || 'pembeli');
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

    function logout(redirectUrl = '/api/auth/view/login') {
        localStorage.removeItem('token');
        localStorage.removeItem('user_id');
        localStorage.removeItem('user_name');
        localStorage.removeItem('user_email');
        localStorage.removeItem('user_role');
        localStorage.removeItem('user_phone');
        window.location.href = redirectUrl;
    }

    return {
        escapeHtml,
        formatRupiah,
        exchangeOAuthSession,
        syncServerCartAndWishlist,
        trackInteraction,
        logout
    };
})();
