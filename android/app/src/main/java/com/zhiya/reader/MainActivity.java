package com.zhiya.reader;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.content.res.ColorStateList;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.PermissionRequest;
import android.webkit.SslErrorHandler;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ImageView;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;
import java.util.Arrays;

public final class MainActivity extends Activity {
    private static final String HOME = "https://m.zhiyahuiben.xyz/";
    private static final String ALTERNATE = "https://zhiyahuiben.xyz/mobile.html";
    private static final int MIC = 11, PICK_FILE = 12;
    private String entry = HOME;
    private boolean mainLoadFailed;
    private WebView web;
    private ScrollView errorPanel;
    private TextView errorText;
    private PermissionRequest pendingMic;
    private boolean micDialogOutstanding;
    private boolean filePickerOutstanding;
    private ValueCallback<Uri[]> fileCallback;

    static boolean trusted(Uri uri) {
        if (uri == null || !"https".equalsIgnoreCase(uri.getScheme())
                || uri.getUserInfo() != null
                || (uri.getPort() != -1 && uri.getPort() != 443)) return false;
        String host = uri.getHost();
        return "m.zhiyahuiben.xyz".equalsIgnoreCase(host)
                || "zhiyahuiben.xyz".equalsIgnoreCase(host);
    }

    private boolean trustedCurrent() {
        return web != null && web.getUrl() != null && trusted(Uri.parse(web.getUrl()));
    }

    private boolean validMic(PermissionRequest request) {
        if (!trustedCurrent() || !trusted(request.getOrigin())) return false;
        Uri current = Uri.parse(web.getUrl());
        return current.getHost().equalsIgnoreCase(request.getOrigin().getHost())
                && Arrays.asList(request.getResources()).contains(PermissionRequest.RESOURCE_AUDIO_CAPTURE);
    }

    private void denyPendingMic() {
        if (pendingMic != null) {
            pendingMic.deny();
            pendingMic = null;
        }
    }

    private void cancelFile() {
        if (fileCallback != null) {
            fileCallback.onReceiveValue(null);
            fileCallback = null;
        }
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setStatusBarColor(Color.rgb(239, 245, 222));
        getWindow().setNavigationBarColor(Color.WHITE);
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR);

        FrameLayout root = new FrameLayout(this);
        web = new WebView(this);
        root.addView(web, new FrameLayout.LayoutParams(-1, -1));
        // Native resources: this page remains usable even when no website can load.
        errorPanel = new ScrollView(this);
        errorPanel.setFillViewport(true);
        errorPanel.setBackgroundColor(Color.rgb(249, 249, 235));

        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setGravity(Gravity.CENTER_VERTICAL);
        content.setPadding(dp(24), dp(28), dp(24), dp(28));
        errorPanel.addView(content, new ScrollView.LayoutParams(-1, -2));

        ImageView mascot = new ImageView(this);
        mascot.setImageResource(R.drawable.yaya_reading);
        mascot.setScaleType(ImageView.ScaleType.FIT_CENTER);
        mascot.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        LinearLayout.LayoutParams mascotParams = new LinearLayout.LayoutParams(dp(104), dp(104));
        mascotParams.gravity = Gravity.CENTER_HORIZONTAL;
        content.addView(mascot, mascotParams);

        TextView heading = errorLabel("芽芽暂时连不上啦", 23, Color.rgb(49, 83, 49));
        heading.setGravity(Gravity.CENTER);
        heading.setTypeface(null, android.graphics.Typeface.BOLD);
        addErrorRow(content, heading, 14);
        TextView intro = errorLabel("知芽需要联网才能继续共读。别着急，试试下面的方法。", 15, Color.rgb(76, 87, 67));
        intro.setGravity(Gravity.CENTER);
        addErrorRow(content, intro, 8);

        LinearLayout guide = new LinearLayout(this);
        guide.setOrientation(LinearLayout.VERTICAL);
        guide.setPadding(dp(16), dp(14), dp(16), dp(14));
        guide.setBackground(rounded(Color.WHITE, 16));
        TextView why = errorLabel("可能的原因", 17, Color.rgb(49, 83, 49));
        why.setTypeface(null, android.graphics.Typeface.BOLD);
        addErrorRow(guide, why, 0);
        addErrorRow(guide, errorLabel("• 当前网络不稳定，或域名解析、服务器连接异常。\n• 手机限制了知芽的联网权限，或系统网页组件与浏览器的网络设置不同。", 14, Color.rgb(67, 75, 63)), 6);
        TextView how = errorLabel("你可以这样做", 17, Color.rgb(49, 83, 49));
        how.setTypeface(null, android.graphics.Typeface.BOLD);
        addErrorRow(guide, how, 14);
        addErrorRow(guide, errorLabel("1. 检查 Wi-Fi 或移动数据，尝试切换网络。\n2. 在手机设置中允许知芽使用 WLAN 和移动数据。\n3. 如果浏览器可以访问，尝试更新系统 Android System WebView；如已配置网络代理，可切换代理状态再试。\n4. 仍无法连接时，可使用下方备用入口或手机浏览器继续阅读。", 14, Color.rgb(67, 75, 63)), 6);
        addErrorRow(content, guide, 18);

        Button retry = errorButton("重新连接", true);
        retry.setOnClickListener(v -> openEntry(entry)); // GET only; no uncertain write replay.
        addErrorRow(content, retry, 18);

        Button alternate = errorButton("切换备用入口", false);
        alternate.setOnClickListener(v -> openEntry(HOME.equals(entry) ? ALTERNATE : HOME));
        addErrorRow(content, alternate, 8);

        Button browser = errorButton("用手机浏览器打开", false);
        browser.setOnClickListener(v -> {
            try { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(entry))); }
            catch (ActivityNotFoundException e) {
                Toast.makeText(this, "未找到浏览器", Toast.LENGTH_SHORT).show();
            }
        });
        addErrorRow(content, browser, 8);

        errorText = errorLabel("", 12, Color.rgb(92, 99, 83));
        errorText.setGravity(Gravity.CENTER);
        errorText.setTextIsSelectable(true);
        addErrorRow(content, errorText, 16);
        root.addView(errorPanel, new FrameLayout.LayoutParams(-1, -1));
        errorPanel.setVisibility(View.GONE);
        setContentView(root);

        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setJavaScriptCanOpenWindowsAutomatically(false);
        settings.setSupportMultipleWindows(false);
        settings.setMediaPlaybackRequiresUserGesture(true);
        settings.setGeolocationEnabled(false);
        if (android.os.Build.VERSION.SDK_INT >= 26) settings.setSafeBrowsingEnabled(true);
        WebView.setWebContentsDebuggingEnabled(false);
        CookieManager cookies = CookieManager.getInstance();
        cookies.setAcceptCookie(true);
        cookies.setAcceptThirdPartyCookies(web, false);

        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if (trusted(uri)) return false;
                if (request.isForMainFrame() && !request.hasGesture()) {
                    mainLoadFailed = true;
                    showError("已阻止非知芽 HTTPS 页面跳转。请切换备用入口。");
                }
                if (request.isForMainFrame() && request.hasGesture()
                        && "https".equalsIgnoreCase(uri.getScheme())) {
                    new AlertDialog.Builder(MainActivity.this)
                        .setMessage("此链接不属于知芽，是否使用浏览器打开？")
                        .setNegativeButton("取消", null)
                        .setPositiveButton("打开", (d, which) -> {
                            try { startActivity(new Intent(Intent.ACTION_VIEW, uri)); }
                            catch (ActivityNotFoundException e) {
                                Toast.makeText(MainActivity.this, "未找到浏览器", Toast.LENGTH_SHORT).show();
                            }
                        }).show();
                }
                return true;
            }
            @Override public void onPageStarted(WebView view, String url, android.graphics.Bitmap icon) {
                mainLoadFailed = false;
                denyPendingMic();
                cancelFile();
                if (!trusted(Uri.parse(url))) {
                    mainLoadFailed = true;
                    view.stopLoading();
                    showError("已阻止不受信任的页面。");
                }
            }
            @Override public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) {
                    mainLoadFailed = true;
                    showError(networkMessage(error.getErrorCode(), request.getUrl()));
                }
            }
            @Override public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse response) {
                if (request.isForMainFrame() && response.getStatusCode() >= 400) {
                    mainLoadFailed = true;
                    showError("知芽页面请求失败（HTTP " + response.getStatusCode() + "）。");
                }
            }
            @Override public void onReceivedSslError(WebView view, SslErrorHandler handler, SslError error) {
                handler.cancel();
                mainLoadFailed = true;
                showError("无法验证安全连接（TLS " + error.getPrimaryError() + "）。请检查系统时间或切换入口。");
            }
            @Override public void onPageFinished(WebView view, String url) {
                CookieManager.getInstance().flush();
                if (!mainLoadFailed && trusted(Uri.parse(url))) errorPanel.setVisibility(View.GONE);
            }
        });

        web.setWebChromeClient(new WebChromeClient() {
            @Override public void onPermissionRequest(PermissionRequest request) {
                if (!validMic(request) || micDialogOutstanding || pendingMic != null) {
                    request.deny();
                    return;
                }
                if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                    request.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
                } else {
                    pendingMic = request;
                    micDialogOutstanding = true;
                    requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, MIC);
                }
            }
            @Override public void onPermissionRequestCanceled(PermissionRequest request) {
                if (pendingMic == request) pendingMic = null;
            }
            @Override public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                if (!trustedCurrent() || filePickerOutstanding) {
                    callback.onReceiveValue(null);
                    return true;
                }
                cancelFile();
                fileCallback = callback;
                filePickerOutstanding = true;
                try {
                    Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT);
                    picker.addCategory(Intent.CATEGORY_OPENABLE);
                    picker.setType("image/*");
                    startActivityForResult(picker, PICK_FILE);
                } catch (ActivityNotFoundException e) {
                    filePickerOutstanding = false;
                    cancelFile();
                }
                return true;
            }
        });
        openEntry(HOME);
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private GradientDrawable rounded(int color, int radius) {
        GradientDrawable drawable = new GradientDrawable();
        drawable.setColor(color);
        drawable.setCornerRadius(dp(radius));
        return drawable;
    }

    private TextView errorLabel(String text, int size, int color) {
        TextView label = new TextView(this);
        label.setText(text);
        label.setTextSize(size);
        label.setTextColor(color);
        label.setLineSpacing(dp(3), 1f);
        return label;
    }

    private void addErrorRow(LinearLayout parent, View view, int topMargin) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2);
        params.topMargin = dp(topMargin);
        parent.addView(view, params);
    }

    private Button errorButton(String text, boolean primary) {
        Button button = new Button(this);
        button.setText(text);
        button.setAllCaps(false);
        button.setTextSize(15);
        button.setTextColor(primary ? Color.WHITE : Color.rgb(49, 83, 49));
        button.setMinHeight(dp(48));
        button.setPadding(dp(12), dp(10), dp(12), dp(10));
        button.setBackground(new RippleDrawable(
                ColorStateList.valueOf(0x227D9C57),
                rounded(primary ? Color.rgb(66, 110, 62) : Color.rgb(226, 237, 207), 12),
                null));
        return button;
    }

    private void openEntry(String url) {
        entry = url;
        web.stopLoading();
        mainLoadFailed = false;
        errorPanel.setVisibility(View.GONE);
        web.loadUrl(url);
    }

    private String networkMessage(int code, Uri uri) {
        String reason;
        switch (code) {
            case WebViewClient.ERROR_HOST_LOOKUP: reason = "域名解析失败"; break;
            case WebViewClient.ERROR_CONNECT: reason = "连接服务器失败"; break;
            case WebViewClient.ERROR_TIMEOUT: reason = "连接超时"; break;
            case WebViewClient.ERROR_FAILED_SSL_HANDSHAKE: reason = "HTTPS 握手失败"; break;
            case WebViewClient.ERROR_REDIRECT_LOOP: reason = "网页重定向循环"; break;
            case WebViewClient.ERROR_IO: reason = "网络传输中断"; break;
            default: reason = "网页加载失败";
        }
        String host = trusted(uri) ? uri.getHost() : "知芽";
        return reason + "（" + code + "）\n" + host;
    }

    private void showError(String message) {
        denyPendingMic();
        cancelFile();
        errorText.setText("连接诊断：" + message);
        if (errorPanel.getVisibility() != View.VISIBLE) errorPanel.scrollTo(0, 0);
        errorPanel.setVisibility(View.VISIBLE);
    }

    @Override public void onRequestPermissionsResult(int code, String[] permissions, int[] grants) {
        super.onRequestPermissionsResult(code, permissions, grants);
        if (code != MIC) return;
        micDialogOutstanding = false;
        PermissionRequest request = pendingMic;
        pendingMic = null;
        if (request == null) return;
        if (grants.length > 0 && grants[0] == PackageManager.PERMISSION_GRANTED && validMic(request))
            request.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
        else request.deny();
    }

    @Override protected void onActivityResult(int code, int result, Intent data) {
        super.onActivityResult(code, result, data);
        if (code != PICK_FILE) return;
        filePickerOutstanding = false;
        ValueCallback<Uri[]> callback = fileCallback;
        fileCallback = null;
        if (callback == null) return;
        Uri uri = result == RESULT_OK && data != null ? data.getData() : null;
        callback.onReceiveValue(trustedCurrent() && uri != null && "content".equals(uri.getScheme())
                ? new Uri[]{uri} : null);
    }

    @Override public void onBackPressed() {
        if (errorPanel.getVisibility() == View.VISIBLE) {
            openEntry(entry);
        } else if (web.canGoBack()) {
            web.goBack();
        } else {
            new AlertDialog.Builder(this).setMessage("退出知芽？")
                .setNegativeButton("继续阅读", null).setPositiveButton("退出", (d, w) -> finish()).show();
        }
    }

    @Override protected void onPause() {
        super.onPause();
        if (web != null) web.onPause();
        CookieManager.getInstance().flush();
    }

    @Override protected void onResume() {
        super.onResume();
        if (web != null) web.onResume();
    }

    @Override protected void onDestroy() {
        denyPendingMic();
        cancelFile();
        if (web != null) {
            web.stopLoading();
            ((android.view.ViewGroup) web.getParent()).removeView(web);
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }
}
