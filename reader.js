(function () {
    const cfg = window.ML_READER_CONFIG;
    if (!cfg || !cfg.speakUrl || !cfg.sesskey) {
        return;
    }

    const style = document.createElement('style');
    style.textContent = `
        .ml-speak-btn {
            display: inline-flex;
            align-items: center;
            margin: 6px 0;
            padding: 5px 12px;
            border-radius: 6px;
            border: 1px solid #0f6cbf;
            background: #f0f7ff;
            color: #0f6cbf;
            font-size: 0.875rem;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.15s ease;
        }
        .ml-speak-btn:hover {
            background: #0f6cbf;
            color: #fff;
        }
        .ml-speak-btn[disabled] {
            opacity: 0.7;
            cursor: wait;
        }
        .ml-selection-popup {
            position: absolute;
            z-index: 10050;
            display: none;
            box-shadow: 0 4px 14px rgba(0, 0, 0, 0.18);
            border-radius: 6px;
        }
        .ml-floating-player {
            position: fixed;
            right: 20px;
            bottom: 20px;
            z-index: 10040;
            width: 360px;
            max-width: calc(100vw - 32px);
            background: #ffffff;
            border: 1px solid #d8e2ef;
            border-radius: 10px;
            box-shadow: 0 10px 28px rgba(15, 40, 80, 0.18);
            padding: 12px 14px;
            display: none;
            font-family: inherit;
        }
        .ml-floating-header {
            display: flex;
            align-items: center;
            justify-content: space-between;
            margin-bottom: 6px;
            font-weight: 600;
            font-size: 0.9rem;
            color: #1e293b;
        }
        .ml-floating-close {
            border: none;
            background: transparent;
            font-size: 1.1rem;
            line-height: 1;
            color: #64748b;
            cursor: pointer;
        }
        .ml-floating-status {
            font-size: 0.82rem;
            color: #475569;
            margin-bottom: 8px;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        .ml-floating-player audio {
            width: 100%;
            height: 36px;
        }
    `;
    document.head.appendChild(style);

    const playerBox = document.createElement('div');
    playerBox.className = 'ml-floating-player';
    const headerTitle = cfg.voiceLabel || 'Giọng giảng viên';
    playerBox.innerHTML = `
        <div class="ml-floating-header">
            <span class="ml-floating-title"></span>
            <button type="button" class="ml-floating-close" title="Đóng">&times;</button>
        </div>
        <div class="ml-floating-status">Sẵn sàng</div>
        <audio controls preload="none"></audio>
    `;
    playerBox.querySelector('.ml-floating-title').textContent = headerTitle;
    document.body.appendChild(playerBox);

    const statusEl = playerBox.querySelector('.ml-floating-status');
    const audioEl = playerBox.querySelector('audio');
    let currentObjectUrl = null;

    playerBox.querySelector('.ml-floating-close').addEventListener('click', function () {
        audioEl.pause();
        playerBox.style.display = 'none';
    });

    async function speakText(text, triggerBtn) {
        const clean = (text || '').replace(/\s+/g, ' ').trim();
        if (!clean) {
            return;
        }
        const clipped = clean.length > 5000 ? clean.slice(0, 5000) : clean;
        const originalLabel = triggerBtn ? triggerBtn.textContent : '';
        if (triggerBtn) {
            triggerBtn.disabled = true;
            triggerBtn.textContent = 'Đang tạo giọng đọc...';
        }
        playerBox.style.display = 'block';
        statusEl.textContent = 'Đang tổng hợp: "' + clipped.slice(0, 60) + (clipped.length > 60 ? '..."' : '"');
        audioEl.pause();

        const body = new URLSearchParams();
        body.set('sesskey', cfg.sesskey);
        body.set('courseid', String(cfg.courseid || 1));
        body.set('text', clipped);

        try {
            const resp = await fetch(cfg.speakUrl, {
                method: 'POST',
                headers: {'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8'},
                body: body.toString(),
                credentials: 'same-origin'
            });
            if (!resp.ok) {
                let msg = 'Không thể tạo giọng đọc.';
                try {
                    const err = await resp.json();
                    if (err && err.error) msg = err.error;
                } catch (_) {}
                throw new Error(msg);
            }
            const blob = await resp.blob();
            if (currentObjectUrl) {
                URL.revokeObjectURL(currentObjectUrl);
            }
            currentObjectUrl = URL.createObjectURL(blob);
            audioEl.src = currentObjectUrl;
            statusEl.textContent = 'Đang phát: "' + clipped.slice(0, 65) + (clipped.length > 65 ? '..."' : '"');
            await audioEl.play();
        } catch (err) {
            statusEl.textContent = err.message || 'Lỗi kết nối dịch vụ giọng đọc.';
        } finally {
            if (triggerBtn) {
                triggerBtn.disabled = false;
                triggerBtn.textContent = originalLabel;
            }
        }
    }

    function attachContentButtons() {
        const selectors = [
            '.course-section .summarytext',
            '.section .summary .no-overflow',
            '.activity-description',
            '#region-main .box.generalbox .no-overflow',
            '.speech-slide'
        ];
        document.querySelectorAll(selectors.join(',')).forEach(function (block) {
            if (block.dataset.mlSpeakBound) {
                return;
            }
            const clone = block.cloneNode(true);
            clone.querySelectorAll('button, script, style, audio').forEach(function (n) { n.remove(); });
            const text = (clone.innerText || clone.textContent || '').replace(/\s+/g, ' ').trim();
            if (text.length < 20) {
                return;
            }
            block.dataset.mlSpeakBound = '1';
            const holder = document.createElement('div');
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'ml-speak-btn';
            btn.textContent = 'Đọc bằng giọng giảng viên';
            btn.addEventListener('click', function (e) {
                e.preventDefault();
                e.stopPropagation();
                speakText(text, btn);
            });
            holder.appendChild(btn);
            block.insertBefore(holder, block.firstChild);
        });
    }

    const popup = document.createElement('div');
    popup.className = 'ml-selection-popup';
    const popBtn = document.createElement('button');
    popBtn.type = 'button';
    popBtn.className = 'ml-speak-btn';
    popBtn.style.margin = '0';
    popBtn.textContent = 'Đọc bằng giọng giảng viên';
    popup.appendChild(popBtn);
    document.body.appendChild(popup);

    let selectedText = '';
    popBtn.addEventListener('mousedown', function (e) {
        e.preventDefault();
        e.stopPropagation();
    });
    popBtn.addEventListener('click', function (e) {
        e.preventDefault();
        e.stopPropagation();
        const toRead = selectedText;
        popup.style.display = 'none';
        if (toRead) {
            speakText(toRead, null);
        }
    });

    document.addEventListener('mouseup', function (e) {
        if (popup.contains(e.target) || playerBox.contains(e.target)) {
            return;
        }
        setTimeout(function () {
            const sel = window.getSelection ? window.getSelection() : null;
            const text = sel ? sel.toString().replace(/\s+/g, ' ').trim() : '';
            if (text.length >= 10 && sel.rangeCount > 0) {
                selectedText = text;
                const rect = sel.getRangeAt(0).getBoundingClientRect();
                popup.style.left = Math.max(12, window.scrollX + rect.left) + 'px';
                popup.style.top = Math.max(12, window.scrollY + rect.top - 42) + 'px';
                popup.style.display = 'block';
            } else {
                popup.style.display = 'none';
            }
        }, 20);
    });

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', attachContentButtons);
    } else {
        attachContentButtons();
    }
})();
