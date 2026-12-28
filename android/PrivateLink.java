package net.mywindow.desk;

import java.net.Proxy;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import javax.net.ssl.*;
import okhttp3.ConnectionPool;
import okhttp3.OkHttpClient;

/** A separate TLS client for one locally scanned certificate, with normal IP SAN checks. */
final class PrivateLink {
    static boolean valid(String address) {
        if (!address.matches("(?:[0-9]{1,3}\\.){3}[0-9]{1,3}:9444@[a-f0-9]{64}")) return false;
        String[] octets=address.substring(0,address.indexOf(':')).split("\\.");
        for(String s:octets)
            if((s.length()>1 && s.startsWith("0")) || Integer.parseInt(s)>255) return false;
        int a=Integer.parseInt(octets[0]), b=Integer.parseInt(octets[1]);
        return a==10 || (a==172 && b>=16 && b<=31) || (a==192 && b==168);
    }

    static OkHttpClient client(OkHttpClient base,String host,String pin) {
        if (host.endsWith(":9443") && pin.isEmpty()) return base;
        if (!valid(host+"@"+pin)) throw new IllegalArgumentException("Invalid private address");
        byte[] expected=new byte[32];
        for(int i=0;i<32;i++) expected[i]=(byte)Integer.parseInt(pin.substring(2*i,2*i+2),16);
        X509TrustManager trust=new X509TrustManager() {
            public void checkClientTrusted(X509Certificate[] chain,String type) throws CertificateException {
                throw new CertificateException("Server identity only");
            }
            public X509Certificate[] getAcceptedIssuers() {return new X509Certificate[0];}
            public void checkServerTrusted(X509Certificate[] chain,String type) throws CertificateException {
                if (chain==null || chain.length==0) throw new CertificateException("Missing certificate");
                chain[0].checkValidity();
                try {
                    byte[] actual=MessageDigest.getInstance("SHA-256").digest(chain[0].getEncoded());
                    if(!MessageDigest.isEqual(expected,actual)) throw new CertificateException("Computer identity changed");
                } catch(GeneralSecurityException e) {throw new CertificateException(e);}
            }
        };
        try {
            SSLContext tls=SSLContext.getInstance("TLS");
            tls.init(null,new TrustManager[]{trust},null);
            return base.newBuilder().proxy(Proxy.NO_PROXY).connectionPool(new ConnectionPool())
                .sslSocketFactory(tls.getSocketFactory(),trust).build();
        } catch(GeneralSecurityException e) {throw new IllegalStateException(e);}
    }
}
