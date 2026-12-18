package com.speakoffapp.app;

import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import androidx.activity.EdgeToEdge;
import com.getcapacitor.BridgeActivity;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginHandle;
import ee.forgr.capacitor.social.login.GoogleProvider;
import ee.forgr.capacitor.social.login.ModifiedMainActivityForSocialLoginPlugin;
import ee.forgr.capacitor.social.login.SocialLoginPlugin;

// Google and Apple sign-in (@capgo/capacitor-social-login): the plugin needs this activity to pass on
// Google's account-permission result and Apple's return link (com.speakoffapp.com://apple-login?...).
public class MainActivity extends BridgeActivity implements ModifiedMainActivityForSocialLoginPlugin {

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        EdgeToEdge.enable(this);
    }

    private SocialLoginPlugin socialLogin() {
        if (getBridge() == null) return null;
        PluginHandle handle = getBridge().getPlugin("SocialLogin");
        if (handle == null) return null;
        Plugin plugin = handle.getInstance();
        return plugin instanceof SocialLoginPlugin ? (SocialLoginPlugin) plugin : null;
    }

    @Override
    public void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode >= GoogleProvider.REQUEST_AUTHORIZE_GOOGLE_MIN && requestCode < GoogleProvider.REQUEST_AUTHORIZE_GOOGLE_MAX) {
            SocialLoginPlugin plugin = socialLogin();
            if (plugin != null) plugin.handleGoogleLoginIntent(requestCode, data);
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        Uri data = intent.getData();
        if (Intent.ACTION_VIEW.equals(intent.getAction()) && data != null && "apple-login".equals(data.getHost())) {
            SocialLoginPlugin plugin = socialLogin();
            if (plugin != null) plugin.handleAppleLoginIntent(intent);
        }
    }

    // Required by the plugin; never called.
    @Override
    public void IHaveModifiedTheMainActivityForTheUseWithSocialLoginPlugin() {}
}
